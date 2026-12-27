/* Zsh ABI adapter. All returned input is allocated by Zsh, not Rust. */
#include "editor.mdh"
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
#include "editor.pro"

extern int rzsh_read(int fd, int context, int flags, int status);
extern size_t rzsh_result(unsigned char *out, size_t cap);
extern int rzsh_command(int kind, char **args);
extern int rzsh_report_probe(int status, size_t start, size_t end, const unsigned char *message, size_t len);
extern int rzsh_complete_query(const unsigned char *line, size_t len, const char *cursor);

static char *current_line;
static int current_cursor;
static char *context_prompt;
static zlong selected_history;
static volatile int editor_events;
static struct ttyinfo editor_cooked;
static struct ttyinfo editor_raw;
static char *probe_message;
static size_t probe_start, probe_end;
static Histent history_cursor;
static int history_cursor_index;

/**/
mod_export void
rzsh_host_line(const unsigned char *bytes, size_t len, size_t cursor)
{
    if (current_line) zsfree(current_line);
    current_line = metafy((char *)bytes, (int)len, META_DUP);
    /* Core ZLE offsets count metafied bytes. */
    { char *prefix = metafy((char *)bytes, (int)cursor, META_DUP);
      current_cursor = (int)strlen(prefix); zsfree(prefix); }
}

/**/
mod_export int
rzsh_host_events(void)
{
    int events;
    /* Zsh signal handlers/traps may allocate. Run them only while Rust has
     * deliberately called back into the host, never inside a Rust allocator. */
    if (queue_front != queue_rear) {
        int level = queue_signal_level();
        int queued = queue_front;
        struct ttyinfo raw;
        /* A trap can print while the cursor is inside the editable frame.
         * Leave that frame before executing it, then make Rust establish a
         * fresh render origin. Plain resize signals still reflow in place. */
        while (queued != queue_rear) {
            queued = (queued + 1) % MAX_QUEUE_SIZE;
            if (sigtrapped[signal_queue[queued]] & ZSIG_TRAPPED) {
                (void)write(SHTTY, "\r\n\033[J", 5);
                editor_events |= 1;
                break;
            }
        }
        gettyinfo(&raw);
        editor_raw = raw;
        settyinfo(&editor_cooked);
        dont_queue_signals();
        restore_queue_signals(level);
        settyinfo(&raw);
    }
    events = editor_events;
    editor_events = 0;
    if (errflag & ERRFLAG_INT) events |= 4;
    if (exit_pending) events |= 8;
    return events;
}

/**/
mod_export size_t
rzsh_host_value(int key, int index, unsigned char *out, size_t cap)
{
    const char *s = "";
    char *copy;
    int len;
    Histent he;
    if (key == 0) s = pwd;
    else if (key == 1) s = home;
    else if (key == 2) {
        /* Snapshot requests are sequential (size, then copy for each index).
         * Walk the ring once instead of searching it again for every entry. */
        if (index == 0 || index < history_cursor_index) {
            history_cursor = gethistent(curhist, GETHIST_EXACT);
            history_cursor_index = 0;
        }
        while (history_cursor && history_cursor_index < index) {
            history_cursor = up_histent(history_cursor);
            history_cursor_index++;
        }
        he = history_cursor;
        if (he) s = he->node.nam;
    } else if (key == 7 || (key == 8 && isset(AUTOCD))) {
        /* Use Zsh's arrays, even when PATH and CDPATH are not exported. */
        char **entry = key == 7 ? path : cdpath;
        if (key == 8 && index-- == 0)
            s = ".";
        else {
            while (entry && *entry && index > 0) {
                entry++;
                index--;
            }
            if (entry && *entry)
                s = **entry ? *entry : ".";
        }
    } else if (key == 3) s = getsparam("RZSH_DURATION");
    else if (key == 4) s = context_prompt;
    else if (key == 5 || key == 6) {
        HashTable tables[3];
        int count, i, bucket, n = 0;
        HashNode node;
        tables[0] = key == 5 ? builtintab : paramtab;
        tables[1] = shfunctab; tables[2] = aliastab;
        count = key == 5 ? 3 : 1;
        for (i = 0; i < count; i++)
            for (bucket = 0; bucket < tables[i]->hsize; bucket++)
                for (node = tables[i]->nodes[bucket]; node; node = node->next)
                    if (n++ == index) { s = node->nam; goto found_name; }
        found_name: ;
    }
    if (!s) s = "";
    copy = ztrdup(s);
    unmetafy(copy, &len);
    if (out && cap >= (size_t)len) memcpy(out, copy, len);
    zsfree(copy);
    return (size_t)len;
}

/**/
mod_export int
rzsh_host_command_may_resolve(const unsigned char *bytes, size_t len)
{
    char *name = metafy((char *)bytes, (int)len, META_DUP);
    int possible = (isset(AUTOCD) && isset(CDABLEVARS)) ||
        isset(CORRECT) || isset(CORRECTALL) ||
        builtintab->getnode(builtintab, name) ||
        shfunctab->getnode(shfunctab, name) ||
        aliastab->getnode(aliastab, name) ||
        reswdtab->getnode(reswdtab, name) ||
        cmdnamtab->getnode2(cmdnamtab, name) ||
        shfunctab->getnode(shfunctab, "command_not_found_handler");
    zsfree(name);
    return possible;
}

/**/
mod_export int
rzsh_host_word_may_expand(const unsigned char *bytes, size_t len, int command)
{
    char *name = metafy((char *)bytes, (int)len, META_DUP);
    char *suffix = command ? strrchr(name, '.') : NULL;
    HashNode alias = isset(ALIASESOPT) ? aliastab->getnode(aliastab, name) : NULL;
    int ambiguous = (alias && (command || (alias->flags & ALIAS_GLOBAL))) ||
        (command && reswdtab->getnode(reswdtab, name)) ||
        (suffix && isset(ALIASESOPT) && sufaliastab->getnode(sufaliastab, suffix + 1));
    zsfree(name);
    return ambiguous;
}

/* 0 complete, 1 incomplete, 2 invalid. No evaluation is performed. */
/**/
mod_export uint64_t
rzsh_host_history(void)
{
    int olderr = errflag, oldstatus = lastval, oldnoerrs = noerrs;
    queue_signals();
    noerrs = 1;
    /* FAST uses Zsh's incremental reader and its existing history options.
     * Fcntl locks may block even in FAST mode; leave those imports to Zsh's
     * normal prompt lifecycle instead of blocking an active picker. */
    if (isset(SHAREHISTORY) && !isset(HISTFCNTLLOCK))
        readhistfile(NULL, 0, HFILE_USE_OPTIONS | HFILE_FAST);
    history_cursor = NULL;
    history_cursor_index = 0;
    errflag = olderr;
    lastval = oldstatus;
    noerrs = oldnoerrs;
    unqueue_signals();
    return (uint64_t)curhist;
}

/**/
mod_export int
rzsh_host_probe(const unsigned char *bytes, size_t len)
{
    Eprog prog;
    char *s;
    int olderr = errflag, oldstatus = lastval, oldnoerrs = noerrs;
    int result, at_eof;
    zlong oldlineno = lineno;
    size_t diagnostic_len = 0, offset;
    zlong diagnostic_line;
    FILE *previous_stream = rzsh_diagnostic_stream, *stream;
    queue_signals();
    if (probe_message) { free(probe_message); probe_message = NULL; }
    stream = open_memstream(&probe_message, &diagnostic_len);
    rzsh_diagnostic_stream = stream;
    pushheap();
    s = metafy((char *)bytes, (int)len, META_HEAPDUP);
    zcontext_save();
    inpush(s, INP_LINENO, NULL);
    strinbeg(0);
    noerrs = 1;
    errflag = 0;
    lineno = 1;
    rzsh_probe_active = 1;
    rzsh_probe_incomplete = 0;
    prog = parse_list();
    at_eof = lexstop;
    diagnostic_line = lineno;
    rzsh_probe_active = 0;
    result = rzsh_probe_incomplete ? 1 : (prog && !(errflag & ERRFLAG_ERROR) ? 0 : (at_eof ? 1 : 2));
    /* A line range is conservative even when aliases change token lengths. */
    probe_start = 0;
    for (offset = 0; offset < len && diagnostic_line > 1; offset++)
        if (bytes[offset] == '\n') { probe_start = offset + 1; diagnostic_line--; }
    probe_end = probe_start;
    while (probe_end < len && bytes[probe_end] != '\n') probe_end++;
    if (result == 1) probe_start = probe_end = len;
    rzsh_probe_incomplete = 0;
    strinend();
    inpop();
    zcontext_restore();
    lineno = oldlineno;
    lastval = oldstatus;
    errflag = olderr;
    noerrs = oldnoerrs;
    popheap();
    rzsh_diagnostic_stream = previous_stream;
    if (stream) fclose(stream);
    unqueue_signals();
    return result;
}

/**/
static int
bin_probe(char *name, char **args, UNUSED(Options ops), UNUSED(int func))
{
    int json = args[0] && !strcmp(args[0], "--json");
    char *s;
    int len, result;
    if ((json && (!args[1] || args[2])) || (!json && args[1])) {
        zwarnnam(name, "usage: rzsh-probe [--json] INPUT"); return 1;
    }
    s = ztrdup(args[json ? 1 : 0]);
    unmetafy(s, &len);
    result = rzsh_host_probe((unsigned char *)s, len);
    zsfree(s);
    if (json) {
        const char *message = result == 0 ? "" : probe_message && *probe_message ? probe_message :
            result == 1 ? "incomplete input" : "invalid syntax";
        return rzsh_report_probe(result, probe_start, probe_end,
            (const unsigned char *)message, strlen(message));
    }
    puts(result == 0 ? "complete" : result == 1 ? "incomplete" : "invalid");
    return 0;
}

/**/
mod_export size_t
rzsh_host_diagnostic(size_t *start, size_t *end, unsigned char *out, size_t cap)
{
    size_t len = probe_message ? strlen(probe_message) : 0;
    *start = probe_start;
    *end = probe_end;
    if (out && cap >= len && len) memcpy(out, probe_message, len);
    return len;
}

/**/
static int
bin_config(UNUSED(char *name), char **args, UNUSED(Options ops), int func)
{
    int result;
    char **raw = zarrdup(args), **p;
    for (p = raw; *p; p++) unmetafy(*p, NULL);
    result = rzsh_command(func, raw);
    freearray(raw);
    return result;
}

/**/
static int
bin_complete(char *name, char **args, UNUSED(Options ops), UNUSED(int func))
{
    const char *cursor = NULL;
    char *line;
    size_t allocation;
    int len, result;
    if (args[0] && !strcmp(args[0], "--help") && !args[1]) {
        puts("usage: rzsh-complete [--cursor BYTE] [--] LINE");
        return 0;
    }
    if (args[0] && !strcmp(args[0], "--cursor") && args[1]) {
        cursor = args[1];
        args += 2;
    }
    if (args[0] && !strcmp(args[0], "--"))
        args++;
    else if (args[0] && args[0][0] == '-')
        goto invalid;
    if (!args[0] || args[1])
        goto invalid;
    allocation = strlen(args[0]) + 1;
    line = ztrdup(args[0]);
    unmetafy(line, &len);
    queue_signals();
    result = rzsh_complete_query((unsigned char *)line, (size_t)len, cursor);
    zfree(line, allocation);
    unqueue_signals();
    return result;
invalid:
    zwarnnam(name, "usage: rzsh-complete [--cursor BYTE] [--] LINE");
    return 2;
}

/**/
static char *
editor_entry(int cmd, va_list ap)
{
    switch (cmd) {
    case ZLE_CMD_READ: {
        char **lp = va_arg(ap, char **);
        char **rp = va_arg(ap, char **);
        int flags = va_arg(ap, int), context = va_arg(ap, int);
        int result;
        size_t len;
        unsigned char *bytes;
        char *line;
        (void)rp;
        if (context_prompt) zsfree(context_prompt);
        context_prompt = context == ZLCON_LINE_START ? ztrdup("") :
            promptexpand(lp ? *lp : NULL, 1, NULL, NULL, NULL);
        if (zleactive) return shingetline();
        gettyinfo(&editor_cooked);
        zleactive = 1;
        queue_signals();
        result = rzsh_read(SHTTY, context, flags, lastval);
        zleactive = 0;
        unqueue_signals();
        if (result) {
            if (result == 1) errflag |= ERRFLAG_INT;
            return NULL;
        }
        len = rzsh_result(NULL, 0);
        bytes = (unsigned char *)zalloc(len + 2);
        rzsh_result(bytes, len);
        bytes[len++] = '\n'; bytes[len] = 0;
        line = metafy((char *)bytes, (int)len, META_REALLOC);
        return line;
    }
    case ZLE_CMD_GET_LINE: {
        int *ll = va_arg(ap, int *), *cs = va_arg(ap, int *);
        *ll = current_line ? (int)strlen(current_line) : 0;
        *cs = current_cursor;
        return ztrdup(current_line ? current_line : "");
    }
    case ZLE_CMD_ADD_TO_LINE: {
        int chr = va_arg(ap, int);
        size_t len = current_line ? strlen(current_line) : 0;
        char *line = (char *)zalloc(len + 2);
        size_t pos = current_cursor < (int)len ? current_cursor : len;
        if (current_line) {
            memcpy(line, current_line, pos);
            memcpy(line + pos + 1, current_line + pos, len - pos);
            zsfree(current_line);
        }
        line[pos] = (char)chr; line[len + 1] = 0;
        current_line = line; current_cursor = (int)pos + 1;
        break;
    }
    case ZLE_CMD_TRASH: editor_events |= 1; break;
    case ZLE_CMD_REFRESH: case ZLE_CMD_RESET_PROMPT: editor_events |= 2; break;
    case ZLE_CMD_SET_KEYMAP: (void)va_arg(ap, int); break;
    case ZLE_CMD_SET_HIST_LINE: selected_history = va_arg(ap, zlong); break;
    case ZLE_CMD_GET_KEY: {
        long timeout = va_arg(ap, long);
        int *timedout = va_arg(ap, int *), *value = va_arg(ap, int *);
        unsigned char c;
        struct ttyinfo before;
        gettyinfo(&before);
        settyinfo(&editor_raw);
        if (timeout < 0) {
            struct timeval tv;
            fd_set fds;
            long hundredths = -(timeout + 1);
            tv.tv_sec = hundredths / 100;
            tv.tv_usec = (hundredths % 100) * 10000;
            FD_ZERO(&fds); FD_SET(SHTTY, &fds);
            if (select(SHTTY + 1, &fds, NULL, NULL, &tv) <= 0) {
                if (timedout) *timedout = 1;
                *value = -1;
                settyinfo(&before);
                break;
            }
        }
        if (timedout) *timedout = 0;
        *value = read(SHTTY, &c, 1) == 1 ? c : -1;
        settyinfo(&before);
        break;
    }
    }
    return NULL;
}

static struct builtin bintab[] = {
    BUILTIN("abbr", 0, bin_config, 0, -1, 0, NULL, NULL),
    BUILTIN("rzsh-config", 0, bin_config, 0, -1, 1, NULL, NULL),
    BUILTIN("rzsh-probe", 0, bin_probe, 1, 2, 0, NULL, NULL),
    BUILTIN("rzsh-complete", BINF_HANDLES_OPTS, bin_complete, 0, -1, 0, NULL, NULL),
};
static struct features module_features = { bintab, 4, NULL, 0, NULL, 0, NULL, 0, 0 };

/**/
int
setup_(UNUSED(Module m))
{
    if (zle_load_state == 1) return 1;
    zle_entry_ptr = editor_entry; zle_load_state = 1;
    return 0;
}
/**/
int
features_(Module m, char ***features)
{
    *features = featuresarray(m, &module_features); return 0;
}
/**/
int
enables_(Module m, int **enables)
{
    return handlefeatures(m, &module_features, enables);
}
/**/
int
boot_(UNUSED(Module m))
{
    return 0;
}
/**/
int
cleanup_(Module m)
{
    /* Rust TLS/configuration live for this shell process. Select providers at startup. */
    if (zle_entry_ptr == editor_entry) return 1;
    return setfeatureenables(m, &module_features, NULL);
}
/**/
int
finish_(UNUSED(Module m))
{
    if (zle_entry_ptr == editor_entry) { zle_entry_ptr = NULL; zle_load_state = 0; }
    if (current_line) { zsfree(current_line); current_line = NULL; }
    if (context_prompt) { zsfree(context_prompt); context_prompt = NULL; }
    if (probe_message) { free(probe_message); probe_message = NULL; }
    return 0;
}

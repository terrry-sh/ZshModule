#ifndef RZSH_ANSI_TERMINAL_H
#define RZSH_ANSI_TERMINAL_H

#define tgetent rzsh_ansi_tgetent
#define tgetflag rzsh_ansi_tgetflag
#define tgetnum rzsh_ansi_tgetnum
#define tgetstr rzsh_ansi_tgetstr
#define tgoto rzsh_ansi_tgoto
#define tputs rzsh_ansi_tputs

int tgetent(char *buffer, const char *term);
int tgetflag(const char *id);
int tgetnum(const char *id);
char *tgetstr(const char *id, char **area);
char *tgoto(const char *cap, int column, int row);
int tputs(const char *text, int affected_lines, int (*out)(int));

#endif

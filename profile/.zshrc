# rzsh's independent interactive profile. No automatic sourcing of ~/.zshrc.
[[ -o interactive ]] || return
HISTSIZE=10000
SAVEHIST=10000
if [[ -n $RZSH_STATE_DIR ]]; then
    command mkdir -p -m 700 -- "$RZSH_STATE_DIR"
    HISTFILE="$RZSH_STATE_DIR/history"
fi
setopt SHARE_HISTORY HIST_IGNORE_DUPS HIST_IGNORE_SPACE EXTENDED_HISTORY
setopt AUTO_CD INTERACTIVE_COMMENTS
unsetopt CORRECT CORRECT_ALL PROMPT_SP
zmodload zsh/datetime
zmodload rzsh/editor || return
function _rzsh_preexec { typeset -gF _RZSH_STARTED=$EPOCHREALTIME }
function _rzsh_precmd {
    local saved=$?
    if (( ${+_RZSH_STARTED} )); then
        typeset -gF RZSH_DURATION=$(( EPOCHREALTIME - _RZSH_STARTED ))
        unset _RZSH_STARTED
    else
        typeset -gF RZSH_DURATION=0
    fi
    return $saved
}
preexec_functions+=(_rzsh_preexec)
precmd_functions+=(_rzsh_precmd)
if [[ -r "$RZSH_CONFIG_DIR/init.zsh" ]]; then
    source "$RZSH_CONFIG_DIR/init.zsh"
fi

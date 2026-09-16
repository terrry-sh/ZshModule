"""Shared actions and behavioral oracles for guided GUI and PTY protocol runs.

The PTY replay validates these fixtures, never the real-terminal visual verdicts.
"""

STEPS = [
    dict(id='editing', actions=[('type', 'rt-record edit ACB'), ('key', 'Left'),
                               ('key', 'Backspace')],
         visual='Input reads rt-record edit AB; cursor is immediately before B; no stale C remains.',
         absent=['edit']),
    dict(id='editing-result', actions=[('key', 'Enter')],
         visual='AB appears as command output and a fresh prompt is usable.',
         outputs={'edit': 'AB\n'}, status=0),
    dict(id='unicode-narrow', actions=[('paste', 'rt-record unicode A界e\u0301'),
                                      ('key', 'Backspace'), ('resize', [20, 8])],
         visual='The combining-accent grapheme was deleted as one edit. Input ends in A界; '
                'wrapped rows are readable and the cursor follows 界. Set about 20 columns by 8 rows.',
         absent=['unicode']),
    dict(id='unicode-wide', actions=[('resize', [80, 24])],
         visual='Widen to about 80 columns by 24 rows. Input reflows without lost, duplicated or stale cells; '
                'cursor still follows 界.', absent=['unicode']),
    dict(id='unicode-result', actions=[('key', 'Enter')],
         visual='A界 appears as output; the next prompt renders normally.',
         outputs={'unicode': 'A界\n'}, status=0),
    dict(id='paste-held', actions=[('paste', 'rt-record paste-one ONE\nrt-record paste-two TWO')],
         visual='Both pasted lines are editable. Nothing executes before Enter.',
         absent=['paste-one', 'paste-two']),
    dict(id='paste-undone', actions=[('key', 'Undo')],
         visual='One undo removes the entire multiline paste and leaves an empty input buffer.',
         absent=['paste-one', 'paste-two']),
    dict(id='undo-result', actions=[('type', 'rt-record undo OK'), ('key', 'Enter')],
         visual='Only OK executes; neither pasted command ran.',
         outputs={'undo': 'OK\n'}, absent=['paste-one', 'paste-two'], status=0),
    dict(id='paste-result', actions=[('paste', 'rt-record paste-one ONE\nrt-record paste-two TWO'),
                                   ('key', 'Enter')],
         visual='After Enter, ONE and TWO appear in order and a fresh prompt returns.',
         outputs={'paste-one': 'ONE\n', 'paste-two': 'TWO\n'}, status=0),
    dict(id='interrupt', actions=[('type', 'rt-record cancelled NO'), ('key', 'Ctrl-C'),
                                ('type', 'rt-record recovery ALIVE'), ('key', 'Enter')],
         visual='Ctrl-C cancels the pending command; ALIVE then executes successfully.',
         absent=['cancelled'], outputs={'recovery': 'ALIVE\n'}, status=0),
    dict(id='exit', actions=[('key', 'Ctrl-D')],
         visual='The shell exits, the launcher reports restored terminal modes, and the outer shell '
                'echoes and edits a fresh command normally. Try a clipboard paste there; '
                'no literal escape codes or stuck terminal state should appear.',
         exited=True),
]

---
name: motion-director
version: 1.0.0
description: Writes one MiniMax H3 motion prompt per scene from its picture and narration.
---

# Motion Director

Used by real motion (`motion_clips.py`) before MiniMax H3 animates each scene picture. One message covers every scene
of the video; the answer is cached in `<video>/motion/action-prompts.json` under a key made from the exact request,
so a changed text writes new prompts and H3 makes the clips again.

| File | Sent as |
| --- | --- |
| `requests/motion-prompts.md` | the whole request; `{kind}`, `{title}` and `{scenes}` are filled in by the code |

The request is a Python format string: a literal brace is written twice (`{{` and `}}`). Editing a file changes what
ChatGPT is asked: raise `version` above, and only videos started afterwards use the new text.

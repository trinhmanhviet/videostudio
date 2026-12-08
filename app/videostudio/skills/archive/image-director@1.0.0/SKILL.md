---
name: image-director
version: 1.0.0
description: Looks at each drawn scene picture, says what it really shows and writes a corrected scene text for a wrong one.
---

# Image Director

Used by the picture review (`scene_review.py`) after ComfyUI has drawn the scene pictures. ChatGPT sees up to four
pictures in one message, each with its narration and the moment it was meant to show.

| File | Sent as |
| --- | --- |
| `requests/picture-review.md` | the whole request; `{kind}`, `{title}`, `{count}` and `{scenes}` are filled in by the code |

The request is a Python format string: a literal brace is written twice (`{{` and `}}`). Editing a file changes what
ChatGPT is asked: raise `version` above, and only videos started afterwards use the new text.

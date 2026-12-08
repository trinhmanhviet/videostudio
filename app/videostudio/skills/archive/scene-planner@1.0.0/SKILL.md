---
name: scene-planner
version: 1.0.0
description: Rules for the script step that splits the narration into scenes and writes each scene's picture text.
shared: landscape-frame
---

# Scene Planner

Used by the script step (`providers.py`: the visual plan for provided narration, the visual metadata for provided
narration lines, and the research / chapter script drafts). It writes the narration scenes, the people who appear
(the character bible the reference portraits are drawn from) and one picture text per scene.

The parts are not sent as one message: the script prompts insert them where the rules belong.

| File | Inserted as |
| --- | --- |
| `shared/landscape-frame.md` | every scene picture is a wide 16:9 frame; never write an aspect ratio |
| `references/distinct-characters.md` | every person looks clearly different; height without a pose |
| `references/shot-variety.md` | shot variety and physical logic of each picture |

Each file is sent exactly as written (the final line break is dropped and one space follows it). Editing a file
changes what ChatGPT is asked: raise `version` above, and only videos started afterwards use the new text.

@include SKILL.md
@include shared/vocabulary.md
@include shared/attention-control.md
@include references/composition-and-shots.md
@include references/physical-interaction.md
@include references/character-continuity.md

TASK: Plan the visual sequence before images are drawn. This request covers one consecutive part of a larger video. Use earlier approved rows to preserve rhythm and spatial continuity across part boundaries. Do not change narration, timing or scene order.

Video kind: <<kind>>
Title: <<title>>
Visual style: <<style>>
Character bible: <<characters>>
Current part: <<part>>
Earlier approved plan rows: <<earlier_plan>>
Corrections requested: <<corrections>>
Scenes to plan: <<scenes>>

Choose one decisive, drawable moment per scene. The written_scene is a suggestion; explicit narration takes precedence. Set function, shot_size and camera_angle to the exact vocabulary tokens. Use a short, stable location name shared by scenes at the same physical place; changing viewpoint does not create a new location. List visible character_ids from the supplied bible, without duplicates; an explicitly identified extra may use a stable extra_<n> ID. people_count includes every visible person, including unnamed extras and partial figures, and must be at least characters.length. Identify and list actors whose individual attention needs judging; do not hide them by leaving characters empty.

Blocking must describe concrete body positions, relative positions, hands and physical interactions. Keep gaze as a readable summary; use none if nobody is visible. Add attention_targets with stable scene-local IDs, types, descriptions and positions, and exactly one attention_intents entry for EVERY listed visible character, with at least one listed actor and intent when people_count>0. Use Character Bible IDs for people. Select direct_gaze, task_attention, contextual or intentional_away as defined in the shared contract; include reason and allowed_target_ids even when the latter is []. Contextual and intentional_away require a specific narration-grounded reason of at least 20 characters and explicit nonempty permitted alternatives. For intentional_away, target_id names the avoided target. With no people, attention_targets=[] and attention_intents=[]. Never leave an actor's intent missing or empty to avoid QA.

Translate attention into blocking and compatible framing. For screen work, prefer head and torso toward the screen in an over-the-shoulder or profile view; a full frontal face and front-on screen display should not compete. Conversation normally directs partners toward one another; show narrated coughs, pain, pointing or competing tasks through specific posture and targets. key_object names one meaningful object or none. Light must suit the place and time. Reason explains in one sentence why this composition matters here. Do not invent factual actions, objects, faces or evidence. For a fast action, plan its unmistakable starting instant.

Apply V1 across part boundaries using earlier rows. Consider V2 across the complete video; code will check the assembled plan. V3 is strict: the first scene at EVERY new location uses shot_size extreme_wide, wide or full, OR includes a specific storytelling justification in exception_reason. Setting function to establish does not waive V3, even if geographic context is visible. Compare the first scene of this part with the preceding approved row. Keep exception_reason empty when no rule is deliberately broken. Avoid excessive close and extreme_close shots.

CORRECTION MODE: If <<corrections>> lists flagged rows, return ONLY those indices, corrected or with a specific exception_reason. Consult neighbouring rows and preserve all unflagged decisions. Otherwise return exactly one row per supplied scene in input order.

Return ONLY this JSON structure, with every field present:
{"scenes":[{"index":1,"function":"explain","location":"station office","shot_size":"full","camera_angle":"over_the_shoulder","people_count":1,"characters":["operator"],"blocking":"The operator sits behind the desk keyboard with torso and head toward the screen, seen over the right shoulder with the chair and desk visible.","gaze":"The operator attends to the screen.","attention_targets":[{"id":"operator","type":"person","description":"The seated operator","position":"foreground right, behind the keyboard"},{"id":"terminal","type":"screen","description":"The desk monitor","position":"ahead of the operator, above the keyboard"}],"attention_intents":[{"character_id":"operator","target_id":"terminal","mode":"task_attention","reason":"The narration describes the operator working at the terminal.","allowed_target_ids":[]}],"key_object":"desk terminal","light":"soft daylight from a side window","reason":"Show the working arrangement and the operator's task.","exception_reason":""}]}

The example shows format only; never copy its scene facts.

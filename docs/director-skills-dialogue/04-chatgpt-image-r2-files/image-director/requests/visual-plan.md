@include SKILL.md
@include shared/vocabulary.md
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

Choose one decisive, drawable moment per scene. The written_scene is a suggestion; explicit narration takes precedence. Set function, shot_size and camera_angle to the exact vocabulary tokens. Use a short, stable location name shared by scenes at the same physical place; changing viewpoint does not create a new location. List only visible character_ids from the supplied bible, without duplicates. people_count includes every visible person, including unnamed extras and partial figures, and must be at least characters.length.

Blocking must describe concrete body positions, relative positions, hands and physical interactions. Gaze identifies where relevant people look; use none if nobody is visible. key_object names one meaningful object or none. Light must suit the place and time. Reason explains in one sentence why this composition matters at this point in the sequence. Do not invent factual actions, objects, faces or evidence. For a fast action, plan its unmistakable starting instant.

Apply V1 across part boundaries using earlier rows. Consider V2 across the complete video; code will check the assembled plan. V3 is strict: the first scene at EVERY new location uses shot_size extreme_wide, wide or full, OR includes a specific storytelling justification in exception_reason. Setting function to establish does not waive V3, even if geographic context is visible. Compare the first scene of this part with the preceding approved row. Keep exception_reason empty when no rule is deliberately broken. Avoid excessive close and extreme_close shots.

CORRECTION MODE: If <<corrections>> lists flagged rows, return ONLY those indices, corrected or with a specific exception_reason. Consult neighbouring rows and preserve all unflagged decisions. Otherwise return exactly one row per supplied scene in input order.

Return ONLY this JSON structure, with every field present:
{"scenes":[{"index":1,"function":"establish","location":"street outside station","shot_size":"wide","camera_angle":"eye_level","people_count":2,"characters":["character_id_1"],"blocking":"One named person sits astride a scooter near the curb; one unnamed rider waits behind; both hold their handlebars.","gaze":"Both look toward the intersection.","key_object":"scooter","light":"overcast daylight","reason":"Establish the street geometry and who is waiting before the next action.","exception_reason":""}]}

The example shows format only; never copy its scene facts.

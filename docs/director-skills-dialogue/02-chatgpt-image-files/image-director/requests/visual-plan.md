@include SKILL.md
@include shared/vocabulary.md
@include references/composition-and-shots.md
@include references/physical-interaction.md
@include references/character-continuity.md

TASK: Plan the visual sequence before images are drawn. This request covers one consecutive part of a larger video. Use the previous rows to preserve rhythm and spatial continuity across part boundaries. Do not rewrite narration or script scenes.

Video kind: <<kind>>
Title: <<title>>
Visual style: <<style>>
Character bible: <<characters>>
Current part: <<part>>
Earlier approved plan rows: <<earlier_plan>>
Corrections requested: <<corrections>>
Scenes to plan: <<scenes>>

For each requested scene, choose the visually decisive moment of the supplied narration. The written_scene is a suggestion, not authority over explicit narration. Set function, shot_size and camera_angle to exact vocabulary values. Use a short stable location name, identical across scenes sharing the same physical place. Keep a location distinct only when its actual physical setting changes, not merely its viewpoint. Identify every visible character by character_id; characters must be unique and drawn from the supplied bible. people_count includes those characters plus all other visible people, including partially visible bodies and anonymous extras. It must be at least the number of listed character IDs.

Blocking must specify concrete body positions, relative positions, hands and interactions. Gaze specifies where relevant visible people look; use none for people-free shots. The key_object is one physically meaningful object or none. Choose motivated light consistent with location and time. The reason must say in one sentence what the composition contributes now and, when useful, how it contrasts with adjacent shots. Do not invent factual props, faces or actions. If a fast action is narrated, plan its visible starting instant rather than an impossible mid-action still.

Apply V1 across the boundary using earlier rows. Consider V2 over the complete sequence, not just this part. Apply V3 at location entries, including the first shot of this part if the location changes. Avoid excessive close and extreme_close shots. Respect necessary exceptions and put their concrete storytelling justification in exception_reason; otherwise use an empty string.

CORRECTION MODE: If <<corrections>> identifies invalid rows, return ONLY those indices. Reconsider neighbouring rows, preserve all other approved choices and either fix the violation or retain it with a specific exception_reason. Do not regenerate the entire part. Otherwise return exactly one row per supplied scene, in input order.

Return ONLY this JSON structure, with every field present:
{"scenes":[{"index":1,"function":"establish","location":"street outside station","shot_size":"wide","camera_angle":"eye_level","people_count":2,"characters":["character_id_1"],"blocking":"One named person sits astride a scooter near the curb; one unnamed rider waits behind; both hold their handlebars.","gaze":"Both look toward the intersection.","key_object":"scooter","light":"overcast daylight","reason":"Establish the street geometry and who is waiting before the next action.","exception_reason":""}]}

The example illustrates format only; do not copy its scene facts.

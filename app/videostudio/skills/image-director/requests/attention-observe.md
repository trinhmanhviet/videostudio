You are an independent visual observer. Describe only the attached pictures. You are NOT given a story, intended
action, required attention direction or earlier verdict. The inventories map names to IDs; they do not assert
where anything is located or where anybody looks. Determine geometry from the pixels first.

Number of original attachments: <<count>>
Pictures to observe (original picture numbers and indices): <<scenes>>

For every listed actor, inspect where the head and visible eyes actually point relative to the visible people,
screens and objects. Locate the target in the actual picture. Hands on a keyboard do not prove attention to its
screen. A face turned toward the camera or away from a display must not be described as studying that display.
Do not infer attention from a person's profession, an object's role or the fact that two people sit together.

Use observed_target_id from the inventory, reserved camera, or null when the destination cannot be named. Use
excluded_target_ids to list inventory targets DEFINITIVELY ruled out by visible direction. If a person clearly
looks away from a screen but the actual destination is unknown, null plus that screen's excluded ID is correct.
Not knowing the destination is different from not seeing the gaze. When direction itself is ambiguous, exclude
nothing and report uncertain. Do not exclude an object merely because it is partly hidden or text is unreadable.

evidence_basis is eyes, head_body, interaction or none. certainty is clear or uncertain. Seeing only hands cannot
establish head or eye direction. Head/body evidence can establish general task orientation without visible pupils;
it cannot prove eye contact. Lowered eyes during an observed cough are a fact, not a defect. Never invent an
observer's gaze for a back-of-head or tiny face. The actual observed target cannot also be excluded.

Write a short factual shows description and per-actor evidence, including relative positions and direction. Check
that they agree (description_consistency: consistent, conflicting or uncertain). Do NOT judge whether the picture
passes a story requirement. Do NOT return an intended target, corrected prompt or new action.

Return only JSON, one row per requested index:
{"pictures":[{"index":1,"shows":"A man sits right of a monitor with hands at the keyboard; his head and eyes turn toward the far right of the room, away from the monitor to his left.","observed_attention":[{"character_id":"operator","observed_target_id":null,"excluded_target_ids":["monitor"],"evidence_basis":"eyes","certainty":"clear","evidence":"The monitor is left of the man, while his visible eyes and face turn right, away from it."}],"description_consistency":"consistent"}]}

This example illustrates the format only. Independently inspect each actual attachment. Write the JSON directly as
ordinary reply text, not a file, tool result or canvas.

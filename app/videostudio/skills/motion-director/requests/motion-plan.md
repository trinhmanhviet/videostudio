@include SKILL.md
@include shared/motion-vocabulary.md
@include shared/attention-control.md
@include references/camera-and-action.md
@include references/minimax-h3.md

TASK: Plan the motion sequence BEFORE writing H3 prompts. This is a text-only request covering one consecutive part of the video. Use the previous approved motion rows for continuity. The Image Director's shows descriptions report the actual drawn starting pictures; do not assume the images contain anything else.

Video kind: <<kind>>
Title: <<title>>
Current part: <<part>>
Earlier approved motion plan: <<earlier_plan>>
Corrections requested: <<corrections>>
Scenes to plan: <<scenes>>

Read each picture_plan's attention_targets and attention_intents alongside actual observed_attention, shows and the supplied QA status. An expected target is not proof of the source picture. Preserve attention when the observations support approval. If attention is failed, uncertain or incomplete, describe the actual head/body orientation honestly in action and end_frame and choose movement that can start there. Do not plan a head turn to repair the source picture; H3 is not a second image redraw. Missing observations are unknown, not aligned. A meaningful hand or object action can preserve the existing head orientation.

For every requested scene, choose exactly one primary camera_move and one subject_motion from the defined vocabulary. The camera move must have a specific narrative purpose stated in move_reason. For static, explain why keeping the viewpoint fixed helps the action. Choose subject_motion based on what visibly changes most, not what the camera does.

Write action as one physically executable main action, 12-300 characters. Base its starting position on shows, then select an outcome supported by narration and the picture_plan. A narrated rapid action may begin at the starting instant depicted in the still. Do not invent additional people, objects, equipment, weather, physical effects or unseen locations. Avoid requiring large face rotations, complicated multi-step movement or an object that is absent from the picture. For a people-free picture, choose meaningful existing object or environmental motion; if nothing can physically move, use a justified modest camera move toward visible information rather than fabricating action.

Write end_frame as a specific, achievable visual state after the action, with the subject still recognizable and the key object accounted for. Account for seconds: generated H3 clips cannot exceed 10 seconds; finish the action and settle before that limit. Preserve connected locations and movement direction. Use contrasting motion choices when they clarify the unfolding story, not merely for variety.

Apply M1 across part boundaries using earlier rows. Consider M2 over the complete video; code validates it after assembly. If intentionally breaking M1 or M2, include a specific storytelling justification of at least 20 characters in exception_reason. Otherwise use "". Do not give the same generic reason to multiple exceptions.

CORRECTION MODE: If <<corrections>> identifies flagged rows, return ONLY those indices, fixed or supported by a valid exception_reason. Preserve all other approved rows and consult adjacent scenes. Otherwise return one row for every input scene, in order.

Return ONLY this JSON structure, with every field present:
{"scenes":[{"index":1,"camera_move":"static","move_reason":"A fixed viewpoint keeps the already visible phone and the character's hands readable during the decision.","subject_motion":"person","action":"The woman tightens her grip on the phone already in her hands and slowly angles it toward herself.","end_frame":"Her hands hold the same phone close to her body; her face and the surrounding desk remain recognizable.","exception_reason":""}]}

The example illustrates structure only; do not copy its facts.

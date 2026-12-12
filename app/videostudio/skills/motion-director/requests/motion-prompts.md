@include SKILL.md
@include shared/attention-control.md
@include references/minimax-h3.md
@include references/camera-and-action.md

TASK: Write one MiniMax H3 image-to-video prompt for each supplied scene. The real starting pictures are attached in the order given by picture numbers. Look at each picture, not merely its shows description. Each clip begins exactly on its attached picture.

Video kind: <<kind>>
Title: <<title>>
Attached picture count: <<count>>
Scenes: <<scenes>>

For every scene, inspect the corresponding attachment first. Its visible contents override both shows and motion_plan when they disagree. Narration sets the factual boundaries; previous_narration and next_narration provide continuity, not permission to animate extra events. Treat motion_plan={} as fallback mode: choose one meaningful, safe action and a justified camera behaviour yourself, avoiding repetitive defaults across this batch. Otherwise follow the approved camera_move, action and end_frame as far as the actual picture physically permits. Never force an impossible planned action onto a different starting picture.

Use the supplied attention plan, observed_attention and computed QA status with the attachment. Keep approved attention stable through the action. If the source has an unresolved attention defect, the opening sentence must describe its real orientation and gaze rather than claim the intended target was achieved. Maintain the real starting pose and choose a feasible action; do not use H3 to fix camera-looking or invent a corrective head rotation. Unknown eyes remain unknown; head/body orientation may establish task_attention without a frontal face. Follow only narration-supported contextual or intentional_away alternatives. Do not put QA labels or target IDs into the H3 prompt.

Write 60-140 English words per prompt. BEGIN with one concise sentence identifying the actual visible subject, starting position, important objects and setting. Immediately describe ONE main physical action using an active verb, direction and plausible consequence. At most two closely connected action beats may complete that single action. Make movement visible and purposeful within the available clip duration, not merely breathing, blinking, hair flutter or camera drift. For people-free shots, use existing environmental or object movement, or a motivated subtle camera move if the scene is inherently still.

Describe the approved camera behaviour in natural English: locked-off camera, gentle push-in, slight pan, slow tilt, restrained tracking or subtle handheld drift. Use only one primary move. Keep framing within the supplied picture; no pull-out, orbit, sweeping travel or invented offscreen space. Keep faces, head count, clothing, objects, setting and lighting consistent. The subject's existing starting pose and orientation must survive; do not make them suddenly turn around or exchange objects. Do not introduce anything absent from the image. If the image shows no flame, smoke or rain, do not name those effects in the generated prompt. Do not describe absent things even in negative instructions.

Specify the final observable image after the action, with important subjects still visible and recognizable. Keep the clip a continuous shot without cuts or visual transformation. Avoid dialogue, subtitles, text and sound instructions; generated audio is discarded. Use positive, direct instructions rather than long lists of prohibitions. Fit the action inside the generated clip, at most 10 seconds even when narration lasts longer.

Return ONLY this JSON structure, one entry per requested scene in input order:
{"scenes":[{"index":1,"prompt":"A woman sits at a desk beneath soft window light, holding a phone with both hands while looking down at it. She gradually tightens her grip, draws the phone slightly closer to her body and angles its screen toward her face. Her gaze follows the small movement and her shoulders lean forward just enough to make the decision visible. The camera stays completely still, preserving her face, both hands, the desk and the existing room. The action is measured and continuous, with no abrupt repositioning. End on her holding the same phone close, shoulders slightly tense, the room and lighting unchanged."}]}

The example illustrates format only. The actual attachments determine the starting image.

@include SKILL.md
@include references/video-quality.md
@include references/minimax-h3.md

TASK: Review MiniMax H3 clips using attached 2x2 contact sheets and ffmpeg diagnostic flags. Each sheet shows four labelled sampled frames, usually start, one-third, two-thirds and end, or samples around a detected fault. Sheets are attached in their numbered order. Judge the generated video, not whether its prompt sounds good.

Video kind: <<kind>>
Title: <<title>>
Attached sheet count: <<count>>
Clips: <<clips>>

For each sheet, inspect the actual tiles in time order. Compare the first tile against shows, then assess whether the planned action is visibly progressing and the end frame is coherent. Examine faces, person count, important objects, orientation, body geometry, frame continuity and unexpected elements. Use sheet_times to understand the samples and ffmpeg_flags to investigate possible black, frozen or jump defects. Samples cannot prove smooth motion between them; a diagnostic flag alone is not proof of a severe defect. Do not claim to have watched continuous footage.

Use severity exactly: none, minor or severe. Severe is reserved for the consequential failures defined in video-quality.md, where one retake has a reasonable chance of helping. A failed essential action, reversed action, melting or duplicated main person, appearing object, prolonged black/frozen output, clear internal jump or main character turning away contrary to the intended shot can qualify. Small softness, minor distortion, incidental drift and stillness with meaningful subject action do not. If the contact sheet cannot establish a defect and ffmpeg evidence is inconclusive, do not declare it severe. Do not fail a scene simply because the planned camera movement is subtle or its action is complete before the final sample.

Set ok=true for none or minor, ok=false only for severe. For none use problems=[]; for minor or severe give short, observable reasons. Only severe receives retake_prompt, 60-140 English words. Begin that prompt with the original starting picture as described by shows, NOT the broken final frame from H3. Keep the same narrative event, visible people and props. Simplify the failed movement, reduce face rotation and physical complexity, or lock the camera if needed. Include one meaningful main action and a stable final image. Do not invent objects, effects, dialogue, sounds or new events. Return retake_prompt="" for none and minor.

Return ONLY this JSON structure, one entry per supplied clip using its scene index:
{"clips":[{"index":1,"ok":true,"severity":"none","problems":[],"retake_prompt":""}]}

The example illustrates format only; assess every actual sheet independently.

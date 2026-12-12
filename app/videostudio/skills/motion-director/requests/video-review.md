@include SKILL.md
@include shared/attention-control.md
@include references/video-quality.md
@include references/minimax-h3.md

TASK: Review MiniMax H3 clips using attached 2x2 contact sheets and ffmpeg diagnostic flags. Each sheet shows four labelled sampled frames, usually start, one-third, two-thirds and end, or samples around a detected fault. Sheets are attached in their numbered order. Judge the generated video, not whether its prompt sounds good.

Video kind: <<kind>>
Title: <<title>>
Attached sheet count: <<count>>
Clips: <<clips>>

For each sheet, inspect the actual tiles in time order. Compare the first tile against shows, then assess whether the planned action is visibly progressing and the end frame is coherent. Examine faces, person count, important objects, orientation, body geometry, frame continuity and unexpected elements. Use sheet_times to understand the samples and ffmpeg_flags to investigate possible black, frozen or jump defects. Samples cannot prove smooth motion between them; a diagnostic flag alone is not proof of a severe defect. Do not claim to have watched continuous footage.

Check attention drift against the supplied attention plan, actual source observations and QA status. Look for a task worker turning toward camera or a partner losing required attention without a narrated reason. Direct_gaze needs visible eye evidence; task_attention may remain clear from head/body orientation, and hand contact alone cannot outweigh a conflicting head or look. Small or hidden eyes are inconclusive rather than a failure. Honour explicit contextual and intentional_away alternatives, including narrated coughs, pain, pointing and competing tasks. Distinguish a source defect already present in the first tile from a new drift during motion; describe unresolved evidence honestly. Apply the existing severity threshold, not an automatic retake for any gaze change.

Use severity exactly: none, minor or severe. Severe is reserved for the consequential failures defined in video-quality.md, where one retake has a reasonable chance of helping. A failed essential action, reversed action, melting or duplicated main person, appearing object, prolonged black/frozen output, clear internal jump or main character turning away contrary to the intended shot can qualify. Small softness, minor distortion, incidental drift and stillness with meaningful subject action do not. If the contact sheet cannot establish a defect and ffmpeg evidence is inconclusive, do not declare it severe. Do not fail a scene simply because the planned camera movement is subtle or its action is complete before the final sample.

Set ok=true for none or minor, ok=false only for severe. For none use problems=[]; for minor or severe give short, observable reasons. Only severe receives retake_prompt, 60-140 English words. Begin that prompt with the original starting picture as described by shows, NOT the broken final frame from H3. Keep the same narrative event, visible people and props. Simplify the failed movement, reduce face rotation and physical complexity, or lock the camera if needed. Include one meaningful main action and a stable final image. Do not invent objects, effects, dialogue, sounds or new events. Return retake_prompt="" for none and minor.

A retake preserves source-supported attention and removes unsupported drift; it must not promise to repair an attention defect already drawn into the source. One video retake remains the maximum; report remaining defects after it.

Return ONLY this JSON structure, one entry per supplied clip using its scene index:
{"clips":[{"index":1,"ok":true,"severity":"none","attention_status":"preserved","attention_evidence":"The visible head and eye directions remain toward the partner throughout the sampled frames.","problems":[],"retake_prompt":""}]}

The example illustrates format only; assess every actual sheet independently.

Return attention_status and attention_evidence independently of severity. A minor label cannot waive visible attention drift. Wrong attention already present in the first tile is source_mismatch, not new drift; uncertain sampled evidence is uncertain, not preserved. Do not assert exact pupil alignment from tiny faces; use the planned attention mode and observable head/body direction.

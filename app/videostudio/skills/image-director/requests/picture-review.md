@include SKILL.md
@include shared/landscape-frame.md
@include shared/attention-control.md
@include references/physical-interaction.md
@include references/character-continuity.md

TASK: Review the actual attached Qwen pictures for a narration-led video. Pictures are attached in the order specified by their picture numbers. Inspect what each picture REALLY shows, not what its prompt intended. Narration is the factual authority; the plan defines intended visual treatment.

Video kind: <<kind>>
Title: <<title>>
Number of attached pictures: <<count>>
Picture-to-scene data: <<scenes>>

FAIL only for meaningful, redraw-fixable problems:
1. Wrong narrated moment, absent essential action, person or object, or a different physical event. A clear setup for rapid action PASSES: a hand reaching toward a phone passes; a person merely standing beside an untouched phone fails when the scene requires grabbing it.
2. Wrong visible headcount relative to narration and plan, duplicated character, clearly incorrect identity, or exposed face of an anonymous real person.
3. Broken physical logic: incorrect riding or seating position, missing hand/object interaction, impossible bodies or objects, unexplained showroom-like props, or geometry that prevents the intended action.
4. Stiff portrait posing instead of required action or conversation.
5. Split panels, inset images, heavy borders or black/grey bands instead of one complete picture.
6. A major contradiction of planned shot size or staging that makes the narrated moment unreadable; harmless framing differences pass.
7. Visible attention contradicts the actor's required target or permitted alternatives. A worker explicitly looking at camera while using a keyboard fails task_attention even if the picture is attractive. Judge actual eyes/head direction; hands touching the task object alone cannot establish attention.

DO NOT FAIL for small differences in style, colour or decoration; garbled or inaccurate writing, screens, labels, signs, numbers, logos, barcodes or document text; or imperfect technical/historical shapes of aircraft, vehicles, weapons, uniforms and machines. Redrawing cannot reliably fix these. Never request a redraw merely to make a picture prettier. When a plan contradicts explicit narration, narration wins; describe the contradiction rather than forcing an incorrect redraw.

For EVERY image, write shows as one or two factual English sentences: visible people and their actual positions, hands, gaze, important objects, place, light and any observable starting action. Describe what IS visible, including defects; never substitute intended action. The animator depends on this description. Do not assign an unseen or uncertain identity to a figure.

Return observed_attention for every listed visible character using the shared contract. Use only target catalog IDs, reserved camera or null; give the actual evidence_basis, consistency and a short English evidence fact. Hidden or small eyes alone do not fail: direct_gaze without visible eye evidence is uncertain, while task_attention can be aligned from coherent head/body orientation. Honour explicit contextual and intentional_away reasons and alternatives. If there are no people, use observed_attention=[]. Check actor coverage in attention_complete; runtime computes it independently.

Before returning, compare observed_attention and its evidence with shows. Set description_consistency to consistent, conflicting or uncertain. A description of someone facing the screen cannot accompany an unexplained observation of camera-looking. Resolve against the attachment if possible; retain conflicting or uncertain if not. Never copy an expected target into an observation. Code computes attention pass/fail/uncertain, so ok=true cannot override mismatched IDs, inadequate evidence or incomplete observations. Uncertainty alone does not call for a redraw: keep ok=true, problems=[] and fixed_prompt="" when no definite image defect exists, while reporting the uncertain observation honestly.

If ok is true, problems=[] and fixed_prompt="". If false, list specific, redraw-fixable problems and write corrected scene_text, usually 250-500 characters, maximum 700. Preserve the approved plan's shot size and camera angle, but express them in NATURAL ENGLISH, NEVER underscore tokens: "Wide shot, eye level:", "Full-body shot, high angle:", "Close-up, over-the-shoulder:", etc. Describe one instant with correct people count, roles, physical positions, hands, key object, location and light. Keep established appearance without repeating looks. Keep the principal subject near the horizontal centre. Do not request readable lettering, exact markings, aspect ratios, panels or animation.

Return ONLY this JSON structure, one entry per attached picture using its scene index:
{"pictures":[{"index":1,"ok":true,"non_attention_ok":true,"shows":"The operator sits behind the keyboard with shoulders and head toward the screen, seen from behind the right shoulder. The face and eyes are hidden.","problems":[],"fixed_prompt":"","observed_attention":[{"character_id":"operator","observed_target_id":"terminal","excluded_target_ids":[],"evidence_basis":"head_body","consistency":"aligned","evidence":"The head and shoulders face the monitor above the keyboard; the eyes are hidden."}],"description_consistency":"consistent","attention_complete":true}]}

The example illustrates the JSON format only. Judge each actual attachment independently.

Report non_attention_ok independently of attention: false only for definite meaningful image defects outside gaze/attention. An unresolved attention account alone does not make this false. Missing non_attention_ok cannot approve a picture.

When the eyes/head visibly point away from the required target but no alternate destination is identifiable, do not confuse that with invisible eyes. Set observed_target_id=null and list the definitively ruled-out catalog IDs in excluded_target_ids with concrete evidence. If direction itself is unknown, excluded_target_ids=[] and consistency=uncertain.

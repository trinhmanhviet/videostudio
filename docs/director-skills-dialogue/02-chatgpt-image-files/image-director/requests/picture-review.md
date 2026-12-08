@include SKILL.md
@include shared/vocabulary.md
@include shared/landscape-frame.md
@include references/physical-interaction.md
@include references/character-continuity.md

TASK: Review the actual attached Qwen pictures for a narration-led video. Attached pictures appear in the same order as their picture numbers below. Inspect each actual image before judging it; do not assume the prompt was followed. The narration is the factual authority and the plan describes the intended visual treatment.

Video kind: <<kind>>
Title: <<title>>
Number of attached pictures: <<count>>
Picture-to-scene data: <<scenes>>

FAIL only for a meaningful, redraw-fixable visual problem:
1. The image depicts the wrong moment, missing essential people or object, wrong action, or a different physical event; a clear starting instant of a rapid action PASSES even if the motion is not yet completed.
2. Incorrect number of people relative to the supported narration and plan, duplication of the same character, a character's clearly wrong identity, or a visible face for a real person whose identity must remain concealed.
3. Broken physical logic: incorrect seating or riding position, important hands not touching or approaching the intended object, impossible body or object geometry, unexplained showroom-like vehicles or props, or an action that cannot proceed from the shown arrangement.
4. Stiff portrait posing instead of the required physical interaction, especially standing straight beside objects that should be used.
5. Multiple panels, split frames, insets, heavy borders or black/grey bands instead of one complete picture.
6. A consequential contradiction of the plan's shot scale or staging that prevents understanding the narrated event. Do not reject harmless framing differences.

DO NOT FAIL for minor style, colour or decorative differences. DO NOT FAIL for garbled, unreadable or incorrect writing, screen text, signs, labels, numbers, logos, barcodes, document content, brand markings, or inability to reproduce exact vehicle, aircraft, weapon, machine, uniform or historical technical shapes. Redrawing cannot reliably repair those. Mention a visible detail in shows only if the animator needs to preserve or work around it. Do not invent a failed criterion to request a prettier image. If a plan contradicts explicit narration, narration wins; do not waste a redraw to enforce a mistaken plan. Such contradictions require upstream correction.

For EVERY image, write shows as one or two precise English sentences describing what is actually visible: number of people, their positions and identifying roles where visually supported, gaze, hands, key objects, environment, light and the relevant starting action. Do not describe unseen or merely intended action. The motion director will use shows to maintain the real starting frame. When identity is unidentifiable, describe the actual visible silhouette or figure rather than assigning a face or identity.

If ok is true: problems must be [] and fixed_prompt must be "". If ok is false: list short, specific, drawable problems and write a corrected scene text of at most 700 characters. Start with the approved plan shot_size and camera_angle, preserving them even if the initial image used the wrong framing. Describe one instant, the correct headcount, each person's role and body position, exact hand/object interaction, place and lighting. Preserve established appearance without repeating the character looks. Keep the crucial subject near the horizontal centre. Do not request readable text, exact marks, aspect ratios, collage panels or animation. Correct only defects a redraw can fix.

Return ONLY this JSON structure, with one entry per input image using its scene index:
{"pictures":[{"index":1,"ok":true,"shows":"Two people sit astride scooters beside the curb, both holding their handlebars and facing the intersection under overcast daylight.","problems":[],"fixed_prompt":""}]}

The example illustrates format only; inspect and describe the actual attachments.

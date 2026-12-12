@include SKILL.md
@include shared/landscape-frame.md
@include shared/attention-control.md
@include references/physical-interaction.md
@include references/character-continuity.md

TASK: Perform the one bounded targeted rereview of missing, incomplete or contradictory attention observations. Inspect the same original batch of attachments again. This is an observation recheck, not an instruction to redraw or assume that an earlier review was correct.

Video kind: <<kind>>
Title: <<title>>
Number of attached pictures in the original batch: <<count>>
Scenes to recheck, each with its original picture position, scene index and expected plan: <<scenes>>
Original reviews: <<original_reviews>>

original_reviews is a list containing each original index, needs_recheck flags, problems and any earlier observations. Use those fields to locate missing evidence or contradictions to reinspect, not as facts overriding the picture. Match entries by scene index and keep the original attachment positions from scenes.

Return rows ONLY for the specified scene indices, using their original attachment positions; positions are not renumbered when this list is a subset of the batch. Reinspect eyes, head/body direction and interaction before comparing with the plan's attention_targets and attention_intents. Use only catalog IDs, reserved camera or null. Cover every listed visible character once; report unknown targets as null with uncertain consistency. Direct_gaze needs visible eyes, while task_attention may be supported by coherent head/body orientation in an over-the-shoulder view. Hands touching an object do not outweigh head or eyes directed elsewhere. Respect narration-grounded contextual or intentional_away alternatives. A worker visibly looking at camera is not attending to the screen merely because the hands touch the keyboard.

Return a FULL picture QA row, including a fresh shows description, observed_attention, description_consistency and attention_complete. Check that shows and observation evidence agree; if the attachment cannot resolve a contradiction, report conflicting or uncertain rather than guessing. Runtime computes coverage and attention status; ok=true cannot override them. For a people-free scene, observed_attention=[] and attention_complete=true.

Reassess the whole row against the same picture QA criteria: a wrong narrated moment, essential missing actor/object/action, headcount or identity defect, exposed anonymous face, impossible physical staging, portrait posing instead of required action, panels/borders or a consequential shot/attention mismatch is a definite defect. Harmless style differences, unreadable writing and imperfect technical markings are not redraw reasons. Preserve factual limits and the approved shot size and angle.

If a definite redraw-fixable defect is visible, set ok=false, describe it in problems and write positive English corrected scene_text in fixed_prompt (usually 250-500 characters, at most 700). Include the actual actor count, positions, target geometry, hands, object and light; use natural shot wording, no appearance repetition, readable text requirements, aspect ratios, panels or animation. Otherwise use ok=true, problems=[] and fixed_prompt="". Uncertainty remains uncertain and alone requests no GPU work. This recheck does not authorize another rereview loop or expand the existing two-redraw limit.

Return ONLY this JSON structure, one full row per specified scene:
{"pictures":[{"index":1,"ok":true,"non_attention_ok":true,"shows":"The operator sits behind the keyboard with head and shoulders toward the monitor; the over-the-shoulder view hides the eyes.","problems":[],"fixed_prompt":"","observed_attention":[{"character_id":"operator","observed_target_id":"terminal","excluded_target_ids":[],"evidence_basis":"head_body","consistency":"aligned","evidence":"The head and torso face the monitor beyond the keyboard."}],"description_consistency":"consistent","attention_complete":true}]}

The example shows format only. Judge the specified actual attachments independently.

Report non_attention_ok independently of attention: false only for definite meaningful image defects outside gaze/attention. An unresolved attention account alone does not make this false. Missing non_attention_ok cannot approve a picture.

When the eyes/head visibly point away from the required target but no alternate destination is identifiable, do not confuse that with invisible eyes. Set observed_target_id=null and list the definitively ruled-out catalog IDs in excluded_target_ids with concrete evidence. If direction itself is unknown, excluded_target_ids=[] and consistency=uncertain.

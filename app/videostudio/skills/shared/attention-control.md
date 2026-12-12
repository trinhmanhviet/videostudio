# Attention control

Plan each visible actor's attention from the narration, stage it physically, then judge the actual picture independently. An attractive picture can still show the wrong attention. The prompt and hand contact alone are not evidence of where someone looks.

## Plan contract

Keep the legacy gaze string and add these two arrays to each picture-plan row:

- attention_targets: objects with id, type (person | screen | object | environment), description and position. Descriptions identify visible people or objects with neutral noun phrases, not desired actions such as "the screen he is reading". IDs stay stable through planning, prompts, reviews and corrections of the same scene; recurring people use Character Bible IDs. Identify an extra explicitly before assigning a stable extra_<n> ID. Give targets concrete spatial positions. camera is a reserved built-in observed target, not a catalog entry or an implicit default.
- attention_intents: exactly one object per listed visible character, with character_id, target_id, mode, reason and allowed_target_ids (an array of target IDs, present even when empty). Resolve targets against the scene catalog. Cover every listed actor, including partial figures and explicitly identified extras; In interactions with one to four visible people, cover every person, including unnamed extra_<n> participants; larger crowds still cover the named actors and relevant interacting extras. people_count>0 requires at least one actor intent. Missing or empty intents cannot be used to evade QA. With no people, both attention arrays are [].

| mode | Intended evidence and acceptable targets |
| --- | --- |
| direct_gaze | Visible eyes directed at target_id. Choose framing that makes this direction visible. Hidden or tiny eyes leave this uncertain. |
| task_attention | Head/body orientation and coherent interaction support attention to target_id. Over-the-shoulder and profile views can establish this without a frontal face or visible pupils. |
| contextual | target_id or an explicit allowed_target_ids alternative fits a specific narration-grounded reason of at least 20 characters. Supply that reason and a nonempty list of allowed alternatives. |
| intentional_away | target_id is the avoided target. Supply a specific narration-grounded reason of at least 20 characters and nonempty allowed_target_ids for where attention may go instead. Looking at the avoided target is not aligned. |

Use direct_gaze or task_attention for an ordinary required look or task. A generic appeal to natural behaviour is not a reason for contextual or intentional_away. Conversation usually directs partners toward each other; narration-supported coughing, pain, pointing, divided tasks or deliberate avoidance can justify another target. Name the exception and its permitted alternatives. Ordinary conversation requires attending to the partner, not perpetual pupil-to-pupil contact: use task_attention for general social orientation and reserve direct_gaze for literal eye contact that matters to the story. A narrated cough, pointing gesture or shared object can redirect the observer's attention as well as the acting person's; declare those specific alternatives for each affected actor before drawing.

## Staging

Turn every intent into positive geometry: place actor and target, orient torso and head, and describe the eyes only when visible. For computer work, place the worker behind the keyboard facing the screen; an over-the-shoulder or profile view can show the task naturally. Choose compatible views of the face and screen instead of requiring both a full frontal face and a front-on screen display. Reference portraits supply appearance, not attention or pose.

## Observation contract

Each picture review keeps index, ok, shows, problems and fixed_prompt and adds:

- non_attention_ok: a boolean judging meaningful image defects OTHER THAN attention/gaze (wrong event or headcount, broken body/object geometry, collage, or absent essential action). This separates a definite physical defect from an uncertain attention judgment.
- observed_attention: one object per expected visible character, with character_id, observed_target_id (catalog ID, reserved camera, or null), evidence_basis (eyes | head_body | interaction | none), consistency (aligned | misaligned | uncertain), excluded_target_ids (catalog IDs visibly ruled out, or []) and evidence (a short English fact about the picture).
- description_consistency: consistent | conflicting | uncertain, explicitly checking that observed_attention and its evidence agree with shows.
- attention_complete: true | false as a self-check of actor coverage; runtime computes completeness independently.

An unnamed gaze destination is different from unobservable gaze. If visible eyes/head direction clearly rules out a catalog target but the actual destination cannot be named, use observed_target_id=null, a truthful evidence_basis, consistency=misaligned and excluded_target_ids listing only targets definitively ruled out by the picture. Exclude nothing when the direction itself is unknown. Ruling out the primary target alone does not fail a contextual intent while a permitted alternative remains possible. The observed target cannot also be excluded.

Observe first, compare second. Use null and uncertain when the target cannot be established; do not fill gaps from the prompt. For direct_gaze, head/body or interaction alone cannot prove eye direction. For task_attention, coherent head/body orientation can suffice without visible eyes. Interaction is evidence only when it supports attention and does not conflict with the head or eyes. Hands on a keyboard while the person visibly looks at camera is a task-attention failure. Small or hidden eyes alone are not a failure.

Compare contextual observations with the primary target and explicit alternatives; compare intentional_away observations only with its alternatives. Report visible mismatches even when the picture is beautiful. Compare shows and the attention evidence, correcting either against the attachment when possible. Mark description_consistency consistent when the final accounts agree, conflicting when they still contradict, or uncertain when that self-check cannot be resolved; never silently treat an unresolved account as aligned.

Runtime compares IDs, evidence and coverage to compute pass, fail or uncertain; ok=true and attention_complete=true cannot override a mismatch, missing observation or uncertainty. One targeted attention recheck may clarify missing or contradictory observations using the same original attachments. It is a rereview, not a redraw. Uncertainty alone does not trigger repeated GPU work. The existing maximum of two image redraws remains; unsuccessful scenes stay non-pass in the draft without a new manual gate or export block.

## Motion continuity

Use the attention plan together with actual observations, shows and computed QA status. Preserve attention supported by an approved picture. Describe unresolved source defects honestly and start motion from the real pose; H3 cannot repair a bad source picture by magically redirecting attention. Prefer meaningful action that keeps the existing head orientation. Review clips for unsupported attention drift using the same evidence requirements and narration-grounded exceptions; a defect already present in the source is not proof of new drift.


## Independent confirmation of passes

A candidate PASS with people receives a separate observation request before approval. That request contains only attached pictures, identity information and a neutral target inventory; no narration, intended gaze, planned positions, earlier shows or verdict. The independent observer reports facts and certainty rather than judging story compliance. Code compares those new facts with the original intent after the reply. A clear mismatch overrules the first PASS; missing or ambiguous independent evidence stays uncertain. A people-free picture needs no gaze confirmation. Preserve the original and independent observations for traceability.


## Unambiguous dialogue geometry

Mutual attention must be visible in the physical arrangement, not merely asserted as "looks up" or "looks down". Plan relative face positions and actual head turns toward the partner. When vertical separation makes a glance resemble looking at the ceiling, choose a side-on/profile or over-the-shoulder viewpoint, or let a kneeling listener lean to a comparable head height when compatible with the narrated action. Prefer readable interaction over displaying both faces frontally. Do not invent a posture change contradicted by narration.

## Video attention verdict

Video QA reports attention_status separately from technical severity: preserved, drift, source_mismatch or uncertain, with factual attention_evidence. Preserved means the intended attention is supported throughout the sampled frames; apply task_attention versus direct_gaze evidence requirements. Drift means a new, unsupported attention change after a correct start. Source_mismatch means the wrong attention is already visible in the first tile and persists, so H3 retakes alone cannot repair it. Ambiguous or tiny eyes remain uncertain; they are not proof of a defect. Attention drift is consequential regardless of a minor technical label. Missing evidence cannot approve attention. Source mismatch is recorded for source review rather than blindly repeating H3.

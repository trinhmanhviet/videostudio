# Attention and gaze control

Approved scope: the owner requested autonomous brainstorming, implementation and verification on 2026-12-10.
The investigation and two design discussions are recorded in `data/eyeline-investigation/`.

## Confirmed failure

Satoshi scenes 44, 47, 53 and 54 contain a person looking away from the screen or hardware wallet involved in the
action. The source reviews match the image SHA-256, describe the wrong direction, and nevertheless say `ok=true`.
Some source prompts already specify the correct target. More prompt adjectives alone cannot fix acceptance.

## Alternatives and decision

1. More gaze wording alone is inexpensive but cannot catch model failures or contradictory reviews.
2. A separate unbounded vision/GPU correction loop is costly, creates needless retries for hidden eyes, and changes
   existing video completion policy.
3. Chosen: per-person attention intent, structured observation, deterministic comparison and one focused recheck.
   Keep the two existing redraw attempts for definite, redraw-fixable image defects.

## Data contract

Skill 1.2.0 advertises `shared/attention-control.md`. Old snapshots remain on their existing requests and parsers.
The visual plan retains `gaze` for narration/readability and adds:

- `attention_targets`: scene-stable IDs, type (`person`, `screen`, `object`, `environment`), description and position.
  Named people reuse their character IDs; an offscreen target is legitimate when its position is meaningful.
- `attention_intents`: character ID, target ID, mode, reason and allowed alternate target IDs. All listed visible
  people need an intent. Small interactions of up to four people include unnamed participants as `extra_<n>`.
- Modes are `direct_gaze`, `task_attention`, `contextual`, `intentional_away`. The last two require a concrete story
  reason and explicit alternatives. The avoided target is not an allowed target for intentional avoidance.

Image QA returns `observed_attention`: character ID, observed target (catalog ID, reserved `camera`, or null), evidence
basis (`eyes`, `head_body`, `interaction`, `none`), consistency and a brief factual observation. It also explicitly
checks whether these statements and `shows` agree. QA must observe the picture, not copy intent into observation.

## Acceptance

- Clear wrong target: fail despite `ok=true` or an erroneous `aligned` label.
- Compatible observed target and adequate evidence: pass. Task attention can use head/body evidence; direct gaze
  requires actual eyes. Hand contact alone does not prove someone is attending to the task.
- Hidden/ambiguous eyes or unknown target: uncertain, never an invented pass/fail.
- Invalid/missing/duplicate observations and description contradictions: one focused rereview. Still ambiguous
  afterwards stays uncertain. Code does not infer free-text semantics using keyword matching.
- Uncertainty alone does not schedule a GPU redraw. Exhausting redraws never upgrades a failing picture to pass.
  Existing production may continue with a draft; quality status remains separate from successful rendering.

## Cache, motion and compatibility

Modern image reviews bind the image hash to the exact plan, narration, schema and skill fingerprint. Changing intent
or skills rechecks the picture. Unchanged inputs reuse the result. Motion receives the plan, observed attention and
source QA status, and must preserve the real starting image without treating unresolved defects as approval.
Motion and clip-review caches include attention context. A technically sound clip from a failing source is not
marked semantically approved. Valid 1.1.0/1.0.0 snapshots and their existing cache keys keep their old paths.

## Verification

Offline tests cover the original failures, multiple people, named targets and aliases, actual exceptions, hidden
eyes, bounded retries, picture mutation during review, context-dependent cache reuse and motion propagation.
Live ChatGPT evaluation uses existing Satoshi pictures, including negative examples and positive cough/task controls;
it does not call ComfyUI or H3. Record model availability, raw answers and computed results separately from tests.
Do not claim generation accuracy from a parser test or call a finite pilot a guarantee for all future pictures.

## Findings from implementation review and the real-image pilot

Independent review found and tests reproduced: reserved camera IDs could be mislabelled as screens; incomplete cache binding could revive an earlier pass after narration changed; unresolved attention contradictions could cause blind redraws; and blank problem strings could reject valid images. The implementation now separates non_attention_ok, propagates the full validated review key, and keeps unresolved attention uncertain.

The real-image pilot demonstrated two further distinctions. A visible wrong direction can exclude the required target even if its actual destination is unnamed; observed excluded_target_ids captures that evidence without interpreting shows. A six-of-seven intermediate pilot also contained an expected-target hallucination. Candidate passes now require an independent observation with no intended attention or prior judgment supplied; only then does code compare against intent. This costs an additional browser turn for passing people pictures and is part of final acceptance.


Nghiệm thu hoàn tất: xem `docs/attention-control-verification-2026-12-10.md` và các artifact được liên kết.

@include SKILL.md
@include shared/landscape-frame.md
@include shared/attention-control.md
@include references/physical-interaction.md
@include references/character-continuity.md

TASK: Convert approved visual-plan rows into drawable English scene_text for Qwen Image. The code adds visual_style and character looks; write ONLY the scene-specific text.

Video kind: <<kind>>
Title: <<title>>
Visual style for context, added by code: <<style>>
Character bible for context, added by code: <<characters>>
Approved plan, including one neighbouring row on either side: <<plan>>
Scenes requiring prompts: <<scenes>>

Return only the requested scene indices in input order. Neighbouring plan rows provide continuity, not additional output entries. Follow each approved plan's shot_size, camera_angle, function, location, headcount, characters, blocking, gaze, attention_targets, attention_intents, key_object and light. Do not re-plan or replace the narrated moment with a generic illustration.

Express each actor's attention as positive physical staging, using target positions and torso/head direction plus eyes when visible. For task_attention, an over-the-shoulder or profile view can show a worker facing the screen without showing the eyes. For direct_gaze, keep the intended eye direction visible. For contextual or intentional_away, stage the specific permitted target and narrated reason; intentional_away must avoid its named target. Keep camera-looking out of ordinary work and conversation staging. Choose compatible face and screen visibility rather than competing frontal views. Write natural scene descriptions, not attention IDs or enum tokens.

IMPORTANT: Begin scene_text with NATURAL ENGLISH shot wording, never JSON vocabulary tokens or underscores. Examples: "Wide shot, eye level:", "Medium shot, low angle:", "Close-up, over-the-shoulder:", "Extreme close-up, profile view:". Convert plan tokens into ordinary photographic language: extreme_wide = extreme wide shot; wide = wide shot; full = full-body shot; medium = medium shot; medium_close = medium close-up; close = close-up; extreme_close = extreme close-up; insert = insert shot. For camera angles use eye level, low angle, high angle, overhead, over-the-shoulder, profile view or point-of-view.

Each scene_text should usually be 250-500 characters; 700 characters is the HARD CEILING, not a target. Show ONE physical moment. State the exact visible headcount when people appear. Name people by role and relative position; describe their body positions, gaze, hands and interaction with the key object. Use necessary location cues and grounded light. If no people appear, describe the meaningful unoccupied space or object. For rapid action, show its clear starting instant and leave the movement to animation.

Do not repeat appearance, height, hair or signature clothing; code supplies those. Do not expose anonymous real people's faces. Avoid prop inventories, readable text, logos, exact markings, multiple moments, panels, alternative compositions, aspect ratio or orientation terms, camera movement and animation instructions. Prefer concise positive physical descriptions.

Return ONLY this JSON structure:
{"scenes":[{"index":1,"scene_text":"Wide shot, eye level: Exactly two people at a street intersection. A woman sits astride her scooter near the curb, both hands gripping the handlebars, while a second rider waits two metres behind her, also seated on a scooter. Both face the traffic signal. Their scooters occupy the same traffic lane, with the curb and crossing visible behind them. Damp pavement reflects the soft overcast daylight."}]}

The example illustrates format only; use the supplied narration and approved plan.

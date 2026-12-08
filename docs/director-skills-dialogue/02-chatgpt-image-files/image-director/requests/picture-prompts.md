@include SKILL.md
@include shared/vocabulary.md
@include shared/landscape-frame.md
@include references/composition-and-shots.md
@include references/physical-interaction.md
@include references/character-continuity.md

TASK: Convert approved visual-plan rows into drawable English scene_text for Qwen Image. The code adds visual_style and character looks separately, so write ONLY the scene-specific image text.

Video kind: <<kind>>
Title: <<title>>
Visual style for context, already added by code: <<style>>
Character bible for context, already added by code: <<characters>>
Approved plan, including one neighbouring row on either side: <<plan>>
Scenes requiring prompts: <<scenes>>

Return only the indices in the scenes list, in its order. Neighbouring plan rows provide continuity and must not produce output entries. For each scene, follow its approved function, shot_size, camera_angle, location, people_count, characters, blocking, key_object and light. Do not independently re-plan the sequence. Explicitly show the intended moment of the narration, not a generic thematic illustration.

Each scene_text must be at most 700 characters and describe ONE coherent still. Start with the approved shot_size and camera_angle, using the exact vocabulary tokens, followed by a colon. State the exact visible headcount when people appear. Describe each person by role and spatial position, then their body position, gaze and what their hands physically do. Make their relationships and any active object unmistakable. For people_count 0, describe an intentionally unoccupied scene or object. Describe the necessary location cues and grounded light. Include only the objects essential to the moment. Show the first instant of a fast action; do not attempt to show its complete motion or aftermath in the same picture.

Do not repeat character appearance, heights, hairstyle or signature clothing; the system supplies those. Do not let a reference portrait impose a standing pose. Do not show the face of an anonymous real person. Do not ask for text, lettering, visible numbers, logos or exact technical markings. A number used to specify the count of people is allowed, but not as something rendered in the image. Do not include aspect ratio or orientation words, a negative-prompt section, a collage, multiple timestamps, alternative compositions, camera movement or animation directions. Prefer positive, spatially precise wording over long prohibitions.

Return ONLY this JSON structure:
{"scenes":[{"index":1,"scene_text":"wide, eye_level: Exactly two people at a street intersection. The woman sits astride her scooter near the curb, both hands gripping the handlebars; a second rider waits behind her. Both face the traffic signal. Wet pavement and overcast daylight."}]}

The example illustrates structure only; use the supplied plan and narration, not its scene facts.

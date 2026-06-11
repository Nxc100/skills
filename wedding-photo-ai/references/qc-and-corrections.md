# QC And Corrections

Read this file when classifying the source image and after every generated round.

## Shot Classification

| Shot | Source image lower edge | Rule |
|---|---|---|
| `full` | complete skirt/train, ankles, or feet | Keep the complete lower silhouette and ground relationship. |
| `medium` | thigh, knee, waist, or hip area | Do not invent feet or a full train. |
| `close` | chest or underarm area | Keep head, shoulders, and chest framing. |
| `closeup` | shoulders/neck and face dominate | Do not zoom out or add torso. |

For couples, classify using the more complete person. When between two classes, choose the wider class because the model tends to crop inward.

## Critical QC

A result passes only when every applicable item passes.

1. Identity: face outline, facial proportions, eyes, nose, lips, expression, age, and temperament still identify the original person.
2. People: correct subject count; both partners remain distinct; relative position and interaction are unchanged.
3. Pose: body orientation, arms, shoulders, head angle, and gaze are unchanged.
4. Clothing: gown/suit design, neckline, embroidery, color, silhouette, veil, crown, bouquet, jewelry, gloves, tie, and train are preserved.
5. Hands: each visible hand is anatomically plausible; finger count, joints, overlap, grip, rings, and nails are coherent.
6. Framing: source shot range, crop, camera height, subject scale, and aspect orientation are preserved.
7. Grounding: full shots have correct feet/train contact, perspective, occlusion, and contact shadow; no floating or cutout halo.
8. Lighting: direction, softness, color temperature, exposure, reflections, and shadows form one exposure with the plate.
9. Depth: foreground, subject plane, background blur, atmospheric perspective, and edge detail are physically coherent.
10. Cleanliness: no text, watermark, logo, repeated patterns, malformed plants, extra people, or obvious AI rendering.
11. Quality: use the native generated asset; no post-generation upscaling or sharpening.

Identity, hands, people count, clothing, and framing are critical failures. Do not accept a result that fails one of them. Even slight visible face drift or finger abnormality is a failure, not a passing result with a residual limitation.

## Acceptance And Stop Rule

QC is an absolute pass/fail gate, not a ranking exercise.

1. Inspect one generated result against the original and every applicable checklist item.
2. If every item passes, record the round as passed, finalize it immediately, and stop generating.
3. If any item fails, record the failed items and correct only those defects in the same conversation.
4. After correction, repeat the complete checklist. Do not inspect only the previously failed items.
5. Do not generate extra passing alternatives and do not choose a "best of three."
6. A result that is improved but still has face, hand, clothing, people-count, framing, grounding, lighting, text, watermark, or obvious AI defects remains failed.
7. If the round cap is reached without a full pass, do not create a `_final` file. Report the failed checks and retain the rounds only as diagnostics.

## Tone Expectations

### `natural`

- Neutral white balance, low-to-moderate saturation, soft contrast.
- Match the plate's existing diffuse daylight.
- No cinematic beam, orange glow, blue cast, heavy bokeh, or artificial rim light.
- Preserve realistic camera texture and moderate depth of field.

### `warm`

- Low-angle warm side/back light with coherent rim light and long soft shadows.
- Warm gold/peach grade without clipping skin or the white gown.
- Background, subject, veil, and ground must share the same light source.

### `overcast`

- Neutral-to-cool directional skylight, soft shadow edges, restrained saturation.
- No warm flare or orange contamination.
- Keep skin healthy rather than cyan.

## Correction Strategy

Correct only observed defects. Preserve the successful parts of the previous round.

- `identity`: face shape, eye spacing/size, nose, lips, expression, or age drift.
- `hands`: finger count, fused fingers, joints, grip, or accessory interaction.
- `people`: missing, duplicated, merged, or swapped subjects.
- `clothing`: changed gown/suit, veil, bouquet, jewelry, color, embroidery, or train.
- `framing`: zoom, crop, body extension, camera height, or subject scale changed.
- `background`: perspective, ground contact, occlusion, depth, texture, or plate structure changed.
- `lighting`: color temperature, direction, shadow, exposure, or contrast mismatch.
- `text`: text, logo, watermark, signage, or generated glyphs.

Every corrected result must independently pass the entire checklist. Relative improvement over a failed result is not acceptance.

After two failed closeup identity rounds, consider a `close` result only if the user permits changing the original framing. Never change framing silently.

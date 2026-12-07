# AI Arcade review and visual direction

AI Arcade works best as a small arcade with three distinct cabinets. The shared lobby should feel welcoming, and each game should look and play like its own world. The player should be able to tell what just happened and what they can do next from one glance at the screen.

## What the project already does well

- A single Nuxt app handles the player journey. The FastAPI gateway handles shared accounts and rankings. The three Python services keep their own game rules and framework dependencies.
- Practice mode gives the team a repeatable testing loop. The repository already has game tests, an evaluation runner, a benchmark pipeline, and separate evidence documents.
- Score calculation, the outcome of a Mystery accusation, and the Kitchen serving decision belong to Python. UI changes should continue to use those server decisions.

## Findings and priorities

| Priority | Finding | Improvement |
| --- | --- | --- |
| P1 | The blanket `data/` rules in `.gitignore` and `.dockerignore` exclude `mystery/data/case.json`, `solution.json`, and the case documents. The running service depends on these bundled fixtures. An existing local checkout can conceal the packaging failure. | Include only the required case fixtures in Git and the mystery image, keep runtime state ignored, and verify a fresh build can open and complete a case. The solution fixture belongs on the service side. |
| P1 | `tests/test_arcade_flow.py` returns early when `ARCADE_E2E_URL` is missing, so pytest can report a pass without exercising Nuxt or the gateway. | Mark the test skipped when the stack is absent and require the live test in CI or the release checklist. |
| P2 | Fridge Wars restores an order with a single GET after refresh. The polling loop in `useKitchen.ts` starts when a new order is submitted. A restored active job can look frozen until the player reloads again. | Reuse one cancellable poller for new and resumed jobs. End at served, refused, or failed, and present a retry action after a network error. |
| P2 | The quiz countdown reaches zero in the browser, but the page stays on the question until an answer request resolves the round. | Add a server-owned expiry action or expiry-on-read path. Test a player doing nothing for the entire countdown and then moving to the next round. |
| P3 | Practice-mode Mystery narration describes dust and a desk even when the player searches the conservatory. The new room art makes that mismatch easy to spot. | Use room-specific practice narration and test that each search returns the description and clues for the selected room. |
| Submission | The checked-in cost report labels its 20 runs per game as practice mode. `SECURITY.md` marks the packet capture screenshots as pending. | Collect real-model cost and latency data and the required HTTP and HTTPS evidence before hand-in. Verify both Player packages and the Developer build from a clean checkout. |

## Visual system shipped in this pass

- **Entry and lobby.** A quiet sign-in scene gives the form clear contrast. The main menu uses the full arcade illustration and offers Play, How to play, Settings, and Exit. Settings opens the existing account controls and Exit signs out.
- **Picker.** Three illustrated cabinet choices update the large preview and color palette. The same selection drives both Let's play and Champion Board. Native radio controls support mouse, touch, and arrow keys.
- **Midnight Mansion.** Warm amber lighting, a scene that follows the selected room, suspect portraits, an evidence column, and a separate accusation and result treatment.
- **Fridge Wars.** Mint lighting, a pantry form, a crew portrait and progress update, and scenes tied to the order's reported stage.
- **Quiz Showdown.** Violet studio lighting, backstage and on-air scenes, host and contestant portraits, answer buttons, and a final scoreboard.
- **Champion Boards.** Each game has its own board scene. The first three ranks use the generated medal sprites.

The original PNGs live under `images/`. The active WebP exports live under `app/public/images/arcade/` with the same relative stems. Keep new exports limited to the artwork each scene uses, and let HTML render every label, score, timer, and answer choice.

## Next gameplay pass for the coding agent

1. **Midnight Mansion.** Lead with one suspect conversation and a persistent case notebook. Give each room a visual hotspot with a keyboard equivalent and a clear searched state. When a clue lands, pin it on the board and keep the text accessible. Try one different case with its own evidence route before adding more artwork.
2. **Fridge Wars.** Make the pantry playable. Offer a few illustrated starter pantries and ingredient chips while keeping typed input. Expose an explicit stage field from the backend for inspection, cooking, safety review, judging, and serving. Give the player a visible choice before a redo, if the assessment's retry flow permits it.
3. **Quiz Showdown.** Let the player see the panel lock in, then reveal their choices after the round closes. Give the timer a labeled progress meter and reserve the podium or confetti art for the match result. Keep the answers and scores readable through the reveal.
4. **Polish.** Test the full journey at phone and desktop widths. Each screen state needs readable text, one obvious next move, keyboard focus, and reduced-motion support. Treat audio and extra animation as optional polish after the three core loops feel good.

## Verification

- The Nuxt production and static builds passed. The app now has a TypeScript project configuration and Node types so `npm run typecheck` runs successfully.
- The four service suites passed all 43 tests. The root suite reported 19 passed and one skip. Its live Nuxt integration test exits early without a running Developer stack URL, so that count alone does not cover the live Developer stack.
- The practice-model evaluator passed 21 cases per game, with three repeats. The run used temporary output so the submission evidence retains its original contents.
- The 47 active WebP files were checked against their source PNGs and decoded successfully. They total about 3.1 MB across all scenes and sprites.
- A browser test ran against the generated Player build and local practice-mode services. It registered a player, opened the how-to page, changed cabinets with the arrow keys, opened a Champion Board, answered a quiz question, served a dish, and searched a Mansion room. The picker, kitchen with a populated leaderboard, and quiz also fit the 375 px viewport.

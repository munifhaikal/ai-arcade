export const arcadeGames = {
  mystery: {
    title: 'Midnight Mansion',
    genre: 'Detective mystery',
    theme: 'amber',
    art: 'midnight-mansion',
    rules: 'Find evidence in Blackthorn Manor and identify both the culprit and the weapon.',
    steps: [
      'Start in the Lounge. Select a ◇ marker to search an area. Follow the named exits to visit other rooms. Use Upstairs to reach the Study and Bedroom.',
      'Open Notebook to read the clues you’ve collected. Expand Case Files to look up a clue or check a suspect’s story.',
      'Select Interrogate, pick a suspect, and ask about something specific, such as where they were. You have 12 questions total. Room searches don’t use them.',
      'When the evidence points to a culprit, select Make accusation. Pick the suspect and a discovered weapon, then review and confirm. The confirmation ends the case.',
    ],
    board: 'midnight-mansion/scenes/champion-board',
  },
  kitchen: {
    title: 'Fridge Wars',
    genre: 'Cooking challenge',
    theme: 'mint',
    art: 'fridge-wars',
    rules: 'Collect leftovers and send the crew a basket. A dish needs at least 7/10 and must pass the allergy check.',
    steps: [
      'Click a labeled station to walk over, or focus the map and move with WASD or the arrow keys. When you’re beside a station, press E or select the action below the map.',
      'Type one ingredient that belongs there and choose Add to basket. Try lemon at Fruit & Veg, yogurt at the Fridge, rice at the Dry Pantry, or leftover pizza at Prepared Dishes.',
      'After collecting all the ingredients you want, go to the Stove to start cooking. Select any allergies, set the number of servings, and choose Cook dish. You can also open Cooking options from your basket.',
      'Watch the crew work, then check the recipe, score, and critic’s notes in View result. The kitchen can redo a low-scoring dish up to twice.',
    ],
    board: 'fridge-wars/scenes/champion-board',
  },
  quiz: {
    title: 'Quiz Showdown',
    genre: 'Timed trivia',
    theme: 'violet',
    art: 'quiz-showdown',
    rules: 'Outscore three AI contestants across five rounds. Each correct answer earns 10 points.',
    steps: [
      'Enter a topic, or keep General Science, then select Start match.',
      'Choose one of the four answers within 30 seconds of the question appearing. A late answer earns zero points.',
      'Read the result, then select Next round when you’re ready. After five rounds, the highest total wins. A tie is shared.',
    ],
    board: 'quiz-showdown/scenes/champion-board',
  },
} as const

export type ArcadeGame = keyof typeof arcadeGames

export function arcadeArt(path: string) {
  return `/images/arcade/${path}.webp`
}

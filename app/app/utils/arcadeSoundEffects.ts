interface Tone {
  frequency: number
  duration: number
  at?: number
  shape?: OscillatorType | 'noise'
  end?: number
  level?: number
}

function melody(frequencies: number[], beat: number, shape: OscillatorType = 'triangle'): Tone[] {
  return frequencies.map((frequency, index) => ({
    frequency, at: index * beat, duration: beat * 1.3, shape,
  }))
}

export const arcadeSoundEffects = {
  controlsOn: melody([494, 740], 0.075),
  panel: [{ frequency: 510, duration: 0.07, end: 670 }],
  error: melody([220, 155], 0.11, 'triangle'),
  kitchenStep: [{ frequency: 500, duration: 0.045, shape: 'noise', level: 0.10 }],
  kitchenStation: melody([330, 494], 0.065),
  kitchenPickup: melody([523, 659, 784], 0.075),
  kitchenRejected: melody([280, 190], 0.105),
  kitchenRemove: [{ frequency: 440, end: 260, duration: 0.115 }],
  kitchenStove: [
    { frequency: 930, shape: 'noise', duration: 0.19, level: 0.18 },
    { frequency: 250, end: 390, duration: 0.1, at: 0.04 },
  ],
  kitchenOrder: melody([294, 392, 587], 0.085),
  inspector: [{ frequency: 640, shape: 'noise', duration: 0.14 }, { frequency: 440, duration: 0.09, at: 0.10 }],
  chef: [
    { frequency: 1900, shape: 'noise', duration: 0.55, level: 0.16 },
    { frequency: 255, end: 95, duration: 0.1, at: 0.15 },
    { frequency: 290, end: 110, duration: 0.1, at: 0.30 },
  ],
  nutritionist: melody([440, 523, 440], 0.095),
  waiter: melody([660, 880], 0.12, 'sine'),
  critic: melody([330, 392, 349], 0.13),
  kitchenRedo: melody([390, 290, 390], 0.095, 'square'),
  kitchenServed: melody([392, 523, 659, 784, 1047], 0.105),
  kitchenRefused: melody([349, 294, 220, 174], 0.12),
  manorCase: melody([196, 294, 370, 294], 0.14),
  manorDoor: [
    { frequency: 294, end: 111, shape: 'triangle', duration: 0.27 },
    { frequency: 550, shape: 'noise', duration: 0.19, level: 0.18 },
  ],
  manorStairs: melody([180, 225, 270], 0.08),
  manorSearch: [{ frequency: 1100, shape: 'noise', duration: 0.18, level: 0.24 }],
  manorEmpty: [{ frequency: 280, end: 220, duration: 0.14, shape: 'sine' }],
  manorClue: melody([370, 554, 740], 0.1, 'sine'),
  manorNotebook: [
    { frequency: 1500, shape: 'noise', duration: 0.09 },
    { frequency: 850, shape: 'noise', duration: 0.11, at: 0.09, level: 0.22 },
  ],
  manorAsk: melody([247, 294], 0.085),
  manorReply: melody([330, 247], 0.09, 'sine'),
  manorFiles: melody([294, 440, 587], 0.095, 'sine'),
  manorAccuse: melody([146, 138, 123], 0.15),
  manorSolved: melody([262, 330, 392, 523, 659], 0.12),
  manorLost: melody([311, 247, 185, 123], 0.16),
  quizStart: melody([392, 523, 659, 784], 0.115, 'square'),
  quizQuestion: melody([523, 740], 0.09, 'square'),
  quizBuzzer: [{ frequency: 235, end: 365, duration: 0.13, shape: 'square', level: 0.22 }],
  quizTick: [{ frequency: 720, duration: 0.055, shape: 'sine', level: 0.24 }],
  quizTime: melody([600, 350, 220], 0.105, 'square'),
  quizCorrect: melody([523, 659, 784, 1047], 0.075, 'square'),
  quizWrong: melody([262, 196, 145], 0.11, 'square'),
  quizFinish: melody([392, 494, 587, 784], 0.14),
  quizWin: melody([392, 523, 659, 784, 659, 1047], 0.12, 'square'),
} satisfies Record<string, Tone[]>

export type ArcadeSound = keyof typeof arcadeSoundEffects

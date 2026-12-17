// OpenUltron (Apache-2.0), adapted to native browser modules for Jarvis AI.
export const PARAM_NAMES = [
    'morph',
    'ring',
    'spin',
    'flow',
    'fire',
    'pulse',
    'heat',
    'ember',
    'ripple',
    'glitch',
    'bright',
    'core',
    'effort',
    'energy',
    'flush',
    'scatter'
];
export const PARAM_INDEX = Object.fromEntries(PARAM_NAMES.map((n, i)=>[
        n,
        i
    ]));
export const ORB_PARAMS = {
    idle: [
        0.00,
        0.0,
        0.35,
        0.10,
        0.10,
        0.5,
        0.00,
        0.00,
        0.0,
        0,
        0.85,
        0.15,
        0,
        0.05,
        0.00,
        0.00
    ],
    wake: [
        0.04,
        0.0,
        0.70,
        0.20,
        0.35,
        1.0,
        0.15,
        0.00,
        0.3,
        0,
        1.15,
        0.45,
        0,
        0.60,
        1.00,
        0.00
    ],
    listen: [
        0.08,
        0.0,
        0.45,
        0.20,
        0.20,
        0.8,
        0.05,
        0.00,
        1.0,
        0,
        1.00,
        0.30,
        0,
        0.20,
        0.00,
        0.12
    ],
    easy: [
        0.40,
        0.0,
        0.60,
        0.35,
        0.25,
        1.0,
        0.12,
        0.00,
        0.0,
        0,
        1.00,
        0.35,
        1,
        0.30,
        0.00,
        0.00
    ],
    normal: [
        0.70,
        0.0,
        1.00,
        0.60,
        0.50,
        1.6,
        0.35,
        0.15,
        0.0,
        0,
        1.10,
        0.50,
        2,
        0.55,
        0.00,
        0.00
    ],
    hard: [
        1.00,
        0.0,
        2.00,
        1.10,
        0.97,
        2.8,
        0.95,
        1.00,
        0.0,
        0,
        1.30,
        1.00,
        3,
        0.80,
        0.00,
        0.00
    ],
    tool: [
        0.35,
        0.9,
        1.20,
        0.80,
        0.45,
        2.0,
        0.35,
        0.00,
        0.0,
        0,
        1.10,
        0.55,
        0,
        0.45,
        0.00,
        0.00
    ],
    speak: [
        0.62,
        0.0,
        0.80,
        0.50,
        0.60,
        1.6,
        0.30,
        0.10,
        0.0,
        0,
        1.15,
        0.60,
        0,
        0.60,
        0.00,
        0.00
    ],
    success: [
        0.04,
        0.0,
        0.60,
        0.30,
        0.30,
        1.0,
        0.20,
        0.00,
        0.0,
        0,
        1.30,
        0.70,
        0,
        0.80,
        0.60,
        0.00
    ],
    error: [
        0.20,
        0.0,
        0.20,
        0.10,
        0.05,
        0.3,
        0.00,
        0.00,
        0.0,
        1,
        0.70,
        0.10,
        0,
        0.00,
        0.00,
        1.00
    ]
};
export const WAKE_MS = 700;
export const DONE_MS = 1800;
export const ERROR_MS = 2600;
export function resolveOrbState(i) {
    if (i.now - i.errorAt < ERROR_MS) return 'error';
    if (i.now - i.wakeAt < WAKE_MS) return 'wake';
    if (i.phase === 'thinking') return i.tools > 0 ? 'tool' : i.effort;
    if (i.phase === 'speaking') return 'speak';
    if (i.now - i.doneAt < DONE_MS) return 'success';
    return i.phase === 'listening' ? 'listen' : 'idle';
}
export class OrbParams {
    tau;
    v = Float32Array.from(ORB_PARAMS.idle);
    constructor(tau = 0.32){
        this.tau = tau;
    }
    step(state, dt) {
        const target = ORB_PARAMS[state];
        const k = 1 - Math.exp(-Math.max(0, Math.min(dt, 0.25)) / this.tau);
        for(let j = 0; j < this.v.length; j++)this.v[j] += (target[j] - this.v[j]) * k;
        return this.v;
    }
    get(name) {
        return this.v[PARAM_INDEX[name]];
    }
}

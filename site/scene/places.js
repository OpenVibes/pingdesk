// Where things stand. The desk is wide on a wide window and deep on a tall one. y = 0 is the top of the desk.
export const DESK_H = 0.92;
export const TRAY = { w: 3.0, d: 2.35, h: 0.52 };

export const PLACES = {
  wide: {
    W: 12.4, D: 6.8, seam: -3.55, drawerX: -0.9, line: 3.4, side: "right",
    tray: [-0.9, -0.75], spike: [2.15, -1.35],
    apps: { bills: [-4.9, -2.05], photos: [-4.9, -0.25], notes: [-4.9, 1.55] },
    homes: [[-1.75, 1.45], [0.0, 1.45]], spots: [[-3.0, 2.45], [1.45, 2.45]],
    phone: [4.85, -1.75, -0.12], cup: [5.45, 2.2], ask: [4.68, 0.4], wait: [2.55, -0.05],
  },
  tall: {
    W: 7.2, D: 10.2, seam: -3.0, drawerX: 0, line: 2.85, side: "front",
    tray: [-0.75, -1.35], spike: [2.3, -1.45],
    apps: { bills: [-2.3, -4.15], photos: [0, -4.15], notes: [2.3, -4.15] },
    homes: [[-1.6, 0.95], [0.15, 0.95]], spots: [[-1.75, 2.1], [1.5, 2.1]],
    phone: [1.8, 4.3, Math.PI / 2 - 0.08], cup: [-2.6, 4.35], ask: [-0.75, 4.05], wait: [0.9, 2.2],
  },
};
PLACES.low = PLACES.wide;

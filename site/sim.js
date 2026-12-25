// The desk itself, small: alerts, leases and two agents that really race for them. No pictures in here.
// The rules are Pingdesk's own; only the times are shorter, so that nobody has to wait fifteen minutes.
export const LEASE = 9, FOLD = 600, STUCK_AFTER = 5;

export class Desk {
  constructor(say = () => {}) { this.say = say; this.now = 0; this.alerts = []; this.keys = new Map(); this.lastId = 41; }

  /** An app posts. The same key again changes nothing; a new change to the same open thing folds into it. */
  post(input) {
    if (this.keys.has(input.key)) return { id: this.keys.get(input.key), folded: false };
    const twin = this.alerts.findLast((a) => a.status === "open" && a.kind === input.kind && a.object === input.object && this.now - a.last <= FOLD);
    if (twin) {
      Object.assign(twin, { count: twin.count + 1, last: this.now, failed: 0, stuck: false });
      this.keys.set(input.key, twin.id); this.say("folded", twin);
      return { id: twin.id, folded: true };
    }
    const alert = { ...input, id: ++this.lastId, status: "open", count: 1, first: this.now, last: this.now, lease: null, failed: 0, stuck: false };
    this.alerts.push(alert); this.keys.set(input.key, alert.id); this.say("posted", alert);
    return { id: alert.id, folded: false };
  }

  open() { return this.alerts.filter((a) => a.status === "open" && !a.stuck); }

  /** Takes the oldest open alert for one agent. Whoever asks second gets an empty list. */
  claim(by) {
    this.expire();
    const alert = this.open()[0];
    if (!alert) { this.say("nothing", null, by); return []; }
    alert.status = "claimed"; alert.lease = { by, until: this.now + LEASE };
    this.say("claimed", alert, by);
    return [alert];
  }

  resolve(alert, by) {
    if (alert.status !== "claimed" || alert.lease.by !== by) return false;
    alert.status = "resolved"; alert.lease = null; this.say("resolved", alert, by);
    return true;
  }

  /** A lease that has run out puts its alert back, and counts as a failed try. */
  expire() {
    for (const a of this.alerts) {
      if (a.status !== "claimed" || a.lease.until > this.now) continue;
      const { by } = a.lease;
      a.status = "open"; a.lease = null; a.failed += 1; a.stuck = a.failed >= STUCK_AFTER;
      this.say("expired", a, by);
    }
  }

  tick(dt) { this.now += dt; this.expire(); }
}

const LASTS = { stamp: 0.62, carry: 0.75, finish: 0.62, empty: 1.35, home: 0.7 };

/** One agent: it notices an open alert, walks to the tray, asks, and works or goes home with nothing. */
export class Agent {
  constructor(name, desk, random = Math.random) { Object.assign(this, { name, desk, random, phase: "idle", t: 0, lasts: 0, alert: null, noticeAt: null }); }

  go(phase, lasts = LASTS[phase]) { this.phase = phase; this.t = 0; this.lasts = lasts; }

  /** Switched off in the middle of whatever it does. It says nothing; only its lease can tell. */
  crash() {
    if (this.phase === "down") return false;
    const held = this.alert && this.alert.status === "claimed" ? this.alert.lease.until - this.desk.now : 0;
    this.go("down", Math.max(held, 0) + 3); this.alert = null; this.noticeAt = null;
    this.desk.say("crashed", null, this.name);
    return true;
  }

  tick(dt) {
    const { desk } = this;
    this.t += dt;
    if (this.phase === "idle") {
      if (!desk.open().length) { this.noticeAt = null; return; }
      this.noticeAt ??= desk.now + 0.25 + this.random() * 0.45;
      if (desk.now >= this.noticeAt) { this.noticeAt = null; this.go("going", 0.7 + this.random() * 0.5); }
      return;
    }
    if (this.t < this.lasts) return;
    if (this.phase === "going") { [this.alert = null] = desk.claim(this.name); this.go(this.alert ? "stamp" : "empty"); }
    else if (this.phase === "stamp") this.go("carry");
    else if (this.phase === "carry") this.go("work", 1.7 + this.random() * 1.4);
    else if (this.phase === "work") this.go("finish");
    else if (this.phase === "finish") { desk.resolve(this.alert, this.name); this.alert = null; this.go("home"); }
    else if (this.phase === "down") { desk.say("back", null, this.name); this.go("home"); }
    else if (this.phase === "empty") this.go("home");
    else this.go("idle", 0);
  }
}

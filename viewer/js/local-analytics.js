/* Local, aggregate product signals. No identifiers, quote values, or network calls. */
((root) => {
  'use strict';
  const KEY = 'propstein_local_analytics_v1';
  const SESSION_KEY = 'propstein_local_visit_v1';
  const steps = ['slate', 'player', 'price', 'save'];
  const empty = () => ({ visits: 0, return_visits: 0, first_session_completions: 0, ledgers_created: 0, last_visit_at: null });
  const read = () => {
    try {
      const value = JSON.parse(localStorage.getItem(KEY) || 'null');
      return value && typeof value === 'object' ? { ...empty(), ...value } : empty();
    } catch (_) { return empty(); }
  };
  const write = (value) => {
    try { localStorage.setItem(KEY, JSON.stringify(value)); } catch (_) {}
  };
  let flow = 0;
  let firstSession = false;

  function visit() {
    firstSession = read().visits <= 1;
    try {
      if (sessionStorage.getItem(SESSION_KEY)) return;
      sessionStorage.setItem(SESSION_KEY, '1');
    } catch (_) {}
    const data = read();
    firstSession = data.visits === 0;
    if (data.visits > 0) data.return_visits += 1;
    data.visits += 1;
    data.last_visit_at = new Date().toISOString();
    write(data);
  }

  function record(step) {
    if (step === 'ledger_created') {
      const data = read();
      data.ledgers_created += 1;
      write(data);
      step = 'save';
    }
    if (step === 'slate') { flow = 1; return; }
    if (step !== steps[flow]) return;
    flow += 1;
    if (flow === steps.length && firstSession) {
      const data = read();
      if (!data.first_session_completions) {
        data.first_session_completions = 1;
        write(data);
      }
    }
  }

  root.PropSteinLocalAnalytics = Object.freeze({ visit, record, read });
})(window);

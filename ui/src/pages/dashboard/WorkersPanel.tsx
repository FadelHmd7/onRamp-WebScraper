// What each worker container is doing right now, one card per worker, with the
// same Robo-N name it has in the yard.

import type { Health } from "../../api";
import { Icon } from "../../components/Icon";
import { Robot } from "../../components/Robot";
import { nicknames } from "../../components/yard/helpers";

export function WorkersPanel({ health }: { health: Health | null }) {
  const list = health?.workers?.list ?? [];
  if (list.length === 0) return null;
  const names = nicknames(list);
  const sorted = [...list].sort((a, b) => a.name.localeCompare(b.name));
  return (
    <div className="panel">
      <h2>
        <Icon name="robot" /> What each worker is doing
      </h2>
      <ul className="worker-cards">
        {sorted.map((w) => (
          <li key={w.name} className={w.current_url ? "busy" : undefined}>
            <Robot mood={w.current_url ? "working" : "idle"} size={40} />
            <div>
              <p className="worker-name">
                <strong>{names.get(w.name)}</strong>
                <span className="url muted">{w.name}</span>
              </p>
              <p className="url worker-now">{w.current_url ?? <span className="muted">idle</span>}</p>
            </div>
            <span className="worker-done" title="Jobs done since this worker started">
              <strong className="num">{w.processed}</strong>
              <span className="muted small">jobs done</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

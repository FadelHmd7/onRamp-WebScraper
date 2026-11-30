import { Robot } from "../Robot";
import type { Worker } from "./helpers";

/**
 * One worker container as a robot. `data-walker` lets the yard animate it when
 * it moves between the dock and a building; the tooltip (hover or keyboard
 * focus) says which container it is and what it is reading.
 */
export function WorkerBot({ worker, nickname }: { worker: Worker; nickname: string }) {
  const busy = worker.current_url !== null;
  const tip = `${nickname} (worker ${worker.name})\n${worker.current_url ?? "Idle"}\n${worker.processed} jobs done`;
  return (
    <li className="bot worker" data-walker={worker.name} data-tip={tip} tabIndex={0}>
      <Robot mood={busy ? "working" : "idle"} size={44} />
      <span className="bot-tag">{nickname}</span>
      <span className="visually-hidden">
        {busy ? `, reading ${worker.current_url}` : ", idle"}, {worker.processed} jobs done
      </span>
    </li>
  );
}

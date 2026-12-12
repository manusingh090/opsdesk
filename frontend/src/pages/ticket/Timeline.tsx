import type { TicketDetail } from "../../api/types";
import { fmt } from "../../components/ui";

/** Every step taken on the ticket, oldest first; agencies see only public entries. */
export default function Timeline({ t, staff }: { t: TicketDetail; staff: boolean }) {
  return (
    <details className="card fold">
      <summary>
        <h3>
          Timeline <span className="count">{t.timeline.length}</span>
        </h3>
      </summary>
      <ol className="timeline">
        {t.timeline.map((e) => (
          <li key={e.id} className={`tl tl-${e.kind}`}>
            <span className="tl-dot" />
            <div>
              <div>{e.summary}</div>
              <div className="muted small">
                {e.actor_label} · {fmt(e.at)}
                {staff && !e.public && " · internal"}
              </div>
            </div>
          </li>
        ))}
      </ol>
    </details>
  );
}

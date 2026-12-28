import { useQuery } from "@tanstack/react-query";

import type { LedgerEvent } from "../../api";
import { describe } from "../../lib/events";
import { dateTime, duration } from "../../lib/format";
import { history } from "../../live";
import { Bones, Failure, StateMark } from "../../ui/kit";
import { TimeMachine } from "../../ui/TimeMachine";

export function HistoryPanel({ id }: { id: string }) {
  const { data, error, refetch } = useQuery(history(id));
  if (error) return <Failure error={error} retry={() => void refetch()} />;
  if (!data) return <Bones lines={6} />;
  return (
    <>
      <TimeMachine events={data} />
      <ol className="events">
        {data.map((event) => (
          <EventRow key={event.seq} event={event} />
        ))}
      </ol>
    </>
  );
}

export function EventRow({ event }: { event: LedgerEvent }) {
  const { text, tone } = describe(event);
  const took = event.data.duration_ms;
  return (
    <li>
      <StateMark tone={tone}>
        <span className="event-text">{text}</span>
      </StateMark>
      <span className="quiet small">
        {dateTime(event.at)}
        {event.actor !== "the vault" && ` by ${event.actor}`}
        {typeof took === "number" && `, took ${duration(took)}`}
      </span>
      <span className="quiet small event-number">Entry {event.seq}</span>
    </li>
  );
}

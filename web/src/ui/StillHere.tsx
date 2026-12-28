import { HandWavingIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "@tanstack/react-router";

import { type Plan, post } from "../api";
import { date, many } from "../lib/format";
import { plan as planQuery, refresh, useMe } from "../live";
import { Button } from "./kit";
import { complain, tell } from "./toast";

/** On every page, once someone's files are about to be passed on although they are sitting right here. */
export function StillHere() {
  const person = useMe();
  const plan = useQuery(planQuery).data;
  const onPlan = useLocation({ select: ({ pathname }) => pathname === "/pass-on" });
  const answer = useMutation({
    mutationFn: (what: "here" | "told") => post<Plan | undefined>(`/plan/${what}`, undefined, person.id),
    onSuccess: (now, what) => {
      refresh("plans");
      // What the vault says, because it may have been a moment too late.
      if (what === "here" && now?.state === "resting" && !now.partly) {
        tell("Good to see you", "It has stopped. Nobody gets your files now.");
      }
    },
    onError: complain,
  });
  if (plan?.state === "started") {
    const said = plan.helpers.filter((helper) => helper.confirmed_at).length;
    return (
      <div className="still-here" role="alert">
        <HandWavingIcon size={28} aria-hidden />
        <p>
          <strong>Are you there?</strong>{" "}
          {said > 0 ? `${many(said, "person says", "people say")} that you are gone. ` : ""}
          Your files go to your people on {date(plan.opens_at!)}.
        </p>
        <Button look="primary" busy={answer.isPending} onClick={() => answer.mutate("here")}>
          I am still here
        </Button>
      </div>
    );
  }
  if (plan?.stopped_at && plan.state === "resting") {
    return (
      <div className="still-here good" role="status">
        <HandWavingIcon size={28} aria-hidden />
        <p>
          <strong>Good to see you.</strong>{" "}
          {plan.partly
            ? "Your files were on their way to your people. That has stopped, but some had been passed on already. The history says which, and under Sharing you can take each one back."
            : "Your files were about to go to your people. You signed in, so that has stopped."}
        </p>
        <Button busy={answer.isPending} onClick={() => answer.mutate("told")}>
          Fine
        </Button>
      </div>
    );
  }
  if (plan?.state === "done" && !onPlan) {
    return (
      <div className="still-here" role="status">
        <HandWavingIcon size={28} aria-hidden />
        <p>
          <strong>Good to see you.</strong>{" "}
          {plan.reason === "helpers" ? "People you trust said that you are gone" : "You had not signed in for a long time"}
          {plan.gave
            ? `, so your files went to your people on ${date(plan.done_at!)}.`
            : ". There was no file left to pass on, so nobody got anything."}
        </p>
        <Link to="/pass-on" className="button">
          See your plan
        </Link>
      </div>
    );
  }
  return null;
}

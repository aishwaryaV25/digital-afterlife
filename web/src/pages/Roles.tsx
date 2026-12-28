import { useQuery } from "@tanstack/react-query";

import { about } from "../live";
import { Heading, Notice, Wide } from "../ui/kit";
import { ABILITIES } from "../ui/roles";
import { Site, Start } from "../ui/Site";

const say = (answer: string | boolean) => (answer === true ? "Yes" : answer === false ? "No" : answer);

/** Who can do what, for anyone who wonders before they have an account. */
export function RolesPage() {
  const vault = useQuery(about).data;
  return (
    <Site>
      <div className="try">
        <div className="hero-words">
          <Heading title="Who can do what" />
          <p>
            Everyone in a vault has an account of their own, and an admin decides what each may do. The vault checks this
            on every single request, not only on the page you see.
          </p>
        </div>
        {vault?.demo_read_only && (
          <Notice>
            This website is a demonstration. Everyone looks around in it as the same visitor, who can read the examples
            and change nothing. Accounts exist in a vault that you or your organisation runs.
          </Notice>
        )}
        <Wide label="Who can do what">
          <table className="table stacks">
            <thead>
              <tr>
                <th scope="col">What</th>
                <th scope="col">Reader</th>
                <th scope="col">Archivist</th>
                <th scope="col">Admin</th>
              </tr>
            </thead>
            <tbody>
              {ABILITIES.map(({ what, reader, archivist, admin }) => (
                <tr key={what}>
                  <th scope="row">{what}</th>
                  <td data-label="Reader">
                    <span>{say(reader)}</span>
                  </td>
                  <td data-label="Archivist">
                    <span>{say(archivist)}</span>
                  </td>
                  <td data-label="Admin">
                    <span>{say(admin)}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Wide>
        <div className="stack">
          <h2>How people get in</h2>
          <p>
            You sign in with an email address and a password, or with your access key, a long secret that you get once.
            Keep the key as a spare. After ten wrong passwords in fifteen minutes, that address has to wait.
          </p>
          <h2>If you forget your password</h2>
          <p>
            Sign in with your access key and choose a new one under “Your account”. If you do not have the key either, an
            admin can give you a link that works once, for a day. The vault sends no emails, so nobody can get in through
            your mailbox.
          </p>
        </div>
        <Start />
      </div>
    </Site>
  );
}

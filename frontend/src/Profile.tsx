/** Who is signed in, as GitHub said at the last sign-in. */

import { useState } from "react";
import type { Me } from "./api";

export function Photo({ me, size }: { me: Me; size: number }) {
  const [missing, setMissing] = useState(false);
  if (!missing) {
    return <img className="photo" src={me.photo} alt="" width={size} height={size} onError={() => setMissing(true)} />;
  }
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" aria-hidden="true">
      <path strokeWidth="1.75" strokeLinecap="round" d="M5 20a7 7 0 0 1 14 0M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8" />
    </svg>
  );
}

export function Profile({ me }: { me: Me }) {
  return (
    <div className="profile">
      <Photo me={me} size={40} />
      <p>
        <strong>{me.name ?? me.login}</strong>
        {me.name && <span>@{me.login}</span>}
        {me.email && <span>{me.email}</span>}
      </p>
    </div>
  );
}

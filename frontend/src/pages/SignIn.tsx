import { ThemeButton, useTheme } from "../theme";

export function SignIn() {
  const dark = useTheme() === "dark"; // the button has the opposite colour
  return (
    <main className="sign-in">
      <div className="who">
        <h1>
          <img src="/favicon.svg" alt="" width="48" height="48" />
          LLM gateway
        </h1>
        <p>
          One address for your AI providers, in OpenAI&rsquo;s format. Paid calls stop before they pass
          the cap you set.
        </p>
      </div>
      <div className="enter">
        <ThemeButton />
        <h2>Sign in or create an account</h2>
        <a className="button primary" href="/login/github">
          <img src={dark ? "/github-black.svg" : "/github-white.svg"} alt="" width="20" height="20" />
          Continue with GitHub
        </a>
        <p className="help">
          We ask GitHub for your name, username, photo and email address, to show you who is signed in.
          We get no access to your code.
        </p>
      </div>
    </main>
  );
}

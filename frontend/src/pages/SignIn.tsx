export function SignIn() {
  return (
    <main className="sign-in">
      <img src="/favicon.svg" alt="" width="40" height="40" />
      <h1>LLM gateway</h1>
      <p>
        One address for your AI providers, in OpenAI&rsquo;s format. Paid calls stop before they pass
        the cap you set.
      </p>
      <a className="button primary" href="/login/github">
        Sign in with GitHub
      </a>
      <p className="help">
        We ask GitHub only who you are. We get no access to your code or your email address.
      </p>
    </main>
  );
}

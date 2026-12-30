export function SignIn() {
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
        <h2>Sign in or create an account</h2>
        <a className="button primary" href="/login/github">
          <picture>
            <source srcSet="/github-black.svg" media="(prefers-color-scheme: dark)" />
            <img src="/github-white.svg" alt="" width="20" height="20" />
          </picture>
          Continue with GitHub
        </a>
        <p className="help">
          We ask GitHub only who you are. We get no access to your code or your email address.
        </p>
      </div>
    </main>
  );
}

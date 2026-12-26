// A sign-in at another service happens in a tab of its own. A browser only lets a page open one from the click
// itself, and the address is not known until the gateway answers, so the tab is opened empty at once and sent on
// when the address arrives. It is cut loose from this page first (no `opener`), so the service's page has no way
// back to this app.

export interface SignInTab {
  /** Send the tab to the sign-in. An empty address (nothing to sign in to) closes it. */
  go: (url: string) => void;
  close: () => void;
}

export function openSignInTab(): SignInTab {
  const tab = typeof window === "undefined" ? null : window.open("about:blank", "_blank");
  if (tab) tab.opener = null;
  return {
    go: (url) => {
      if (!tab || tab.closed) {
        if (url) window.location.assign(url); // the tab was blocked: sign in here, and come back by the browser's Back
      } else if (url) tab.location.replace(url);
      else tab.close();
    },
    close: () => tab?.close(),
  };
}

/** The part of an address that says who gets what is typed: `api.github.com`. */
export function hostOf(url: string): string {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "expo-router";
import { ActionButton, Notice, Page } from "../src/components";
import { readAuthSession } from "../src/api/session";
import { en } from "../src/i18n/en";

export default function IndexScreen() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  const resolveInitialRoute = useCallback(async (): Promise<void> => {
    try {
      const session = await readAuthSession();
      router.replace(session ? "/unlock" : "/welcome");
    } catch {
      setError(en.errors.generic);
    }
  }, [router]);

  useEffect(() => {
    void resolveInitialRoute();
  }, [resolveInitialRoute]);

  if (error) {
    return (
      <Page title={en.brand}>
        <Notice danger>{error}</Notice>
        <ActionButton
          label={en.home.retry}
          onPress={() => void resolveInitialRoute()}
        />
        <ActionButton
          label={en.login.submit}
          onPress={() => router.replace("/login")}
          secondary
        />
      </Page>
    );
  }
  return <Page title={en.brand} subtitle={en.home.loading} />;
}

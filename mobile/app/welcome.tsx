import { useRouter } from "expo-router";
import { ActionButton, Page } from "../src/components";
import { en } from "../src/i18n/en";

export default function WelcomeScreen() {
  const router = useRouter();

  return (
    <Page title={en.welcome.title} subtitle={en.welcome.subtitle}>
      <ActionButton
        label={en.welcome.acceptInvite}
        onPress={() => router.push("/accept-invite")}
      />
      <ActionButton
        label={en.welcome.signIn}
        onPress={() => router.push("/login")}
        secondary
      />
    </Page>
  );
}

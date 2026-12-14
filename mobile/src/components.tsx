import type { ReactNode } from "react";
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  SafeAreaView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type TextInputProps,
} from "react-native";
import { en } from "./i18n/en";
import { theme } from "./theme";

export function Page({
  children,
  title,
  subtitle,
}: {
  children?: ReactNode;
  title: string;
  subtitle?: string;
}) {
  return (
    <SafeAreaView style={styles.safeArea}>
      <ScrollView
        contentContainerStyle={styles.page}
        keyboardShouldPersistTaps="handled"
      >
        <Text style={styles.brand}>{en.brand}</Text>
        <View style={styles.heading}>
          <Text style={styles.title}>{title}</Text>
          {subtitle ? <Text style={styles.subtitle}>{subtitle}</Text> : null}
        </View>
        {children}
      </ScrollView>
    </SafeAreaView>
  );
}

export function Field({ label, ...props }: TextInputProps & { label: string }) {
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{label}</Text>
      <TextInput
        {...props}
        accessibilityLabel={label}
        placeholderTextColor={theme.colors.muted}
        style={[styles.input, props.style]}
      />
    </View>
  );
}

export function ActionButton({
  label,
  onPress,
  disabled = false,
  loading = false,
  secondary = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  loading?: boolean;
  secondary?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled, busy: loading }}
      disabled={disabled || loading}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        secondary && styles.secondaryButton,
        pressed && !disabled && styles.buttonPressed,
        (disabled || loading) && styles.buttonDisabled,
      ]}
    >
      {loading ? (
        <ActivityIndicator
          color={secondary ? theme.colors.primary : "#FFFFFF"}
        />
      ) : (
        <Text
          style={[styles.buttonText, secondary && styles.secondaryButtonText]}
        >
          {label}
        </Text>
      )}
    </Pressable>
  );
}

export function Notice({
  children,
  danger = false,
}: {
  children: string;
  danger?: boolean;
}) {
  return (
    <Text
      accessibilityLiveRegion="polite"
      style={[styles.notice, danger && styles.dangerNotice]}
    >
      {children}
    </Text>
  );
}

export function LinkButton({
  label,
  onPress,
}: {
  label: string;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      style={({ pressed }) => [
        styles.linkButton,
        pressed && styles.linkPressed,
      ]}
    >
      <Text style={styles.linkText}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  safeArea: {
    flex: 1,
    backgroundColor: theme.colors.background,
  },
  page: {
    backgroundColor: theme.colors.background,
    paddingHorizontal: theme.spacing.lg,
    paddingTop: theme.spacing.xl,
    paddingBottom: theme.spacing.lg,
    flexGrow: 1,
  },
  brand: {
    color: theme.colors.primary,
    fontSize: 18,
    fontWeight: "800",
    letterSpacing: 0.3,
  },
  heading: {
    marginTop: theme.spacing.xl,
    marginBottom: theme.spacing.lg,
  },
  title: {
    color: theme.colors.text,
    fontSize: 26,
    fontWeight: "700",
    lineHeight: 34,
  },
  subtitle: {
    color: theme.colors.muted,
    fontSize: 16,
    lineHeight: 24,
    marginTop: theme.spacing.sm,
  },
  field: {
    marginBottom: theme.spacing.md,
  },
  label: {
    color: theme.colors.text,
    fontSize: 16,
    fontWeight: "600",
    marginBottom: theme.spacing.xs,
  },
  input: {
    minHeight: 52,
    borderColor: theme.colors.border,
    borderRadius: 10,
    borderWidth: 1,
    backgroundColor: theme.colors.surface,
    color: theme.colors.text,
    fontSize: 18,
    paddingHorizontal: theme.spacing.md,
  },
  button: {
    minHeight: 52,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 10,
    backgroundColor: theme.colors.primary,
    marginTop: theme.spacing.sm,
    paddingHorizontal: theme.spacing.md,
  },
  secondaryButton: {
    backgroundColor: theme.colors.surface,
    borderColor: theme.colors.primary,
    borderWidth: 1,
  },
  buttonPressed: {
    backgroundColor: theme.colors.primaryPressed,
  },
  buttonDisabled: {
    opacity: 0.6,
  },
  buttonText: {
    color: "#FFFFFF",
    fontSize: 16,
    fontWeight: "700",
  },
  secondaryButtonText: {
    color: theme.colors.primary,
  },
  linkButton: {
    minHeight: 48,
    alignItems: "center",
    justifyContent: "center",
    marginTop: theme.spacing.sm,
  },
  linkPressed: {
    opacity: 0.7,
  },
  linkText: {
    color: theme.colors.primary,
    fontSize: 16,
    fontWeight: "600",
    textDecorationLine: "underline",
  },
  notice: {
    color: theme.colors.noticeText,
    backgroundColor: theme.colors.notice,
    borderRadius: 8,
    fontSize: 16,
    lineHeight: 23,
    marginVertical: theme.spacing.sm,
    padding: theme.spacing.md,
  },
  dangerNotice: {
    color: theme.colors.danger,
    backgroundColor: "#FCE8E6",
  },
});

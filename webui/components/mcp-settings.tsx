/*
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

"use client";

import { useEffect, useState } from "react";
import { Cable } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { apiFetch, readApiResponseBody } from "@/lib/api-client";
import { WEBUI } from "@/lib/i18n";
import { useI18n } from "@/lib/i18n/provider";

interface McpSettings {
  enabled: boolean;
  write: boolean;
  can_write: boolean;
  has_token: boolean;
  has_admin_token: boolean;
  public_origin?: string;
  has_management?: boolean;
  dns_ip: string;
  dns_port: number;
}

export function McpSettingsCard() {
  const { t } = useI18n();
  const labels = WEBUI.settings;
  const [pendingAdminToken, setPendingAdminToken] = useState("");
  const [pendingToken, setPendingToken] = useState("");
  const [settings, setSettings] = useState<McpSettings | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [clearManagement, setClearManagement] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  function edit(values: Partial<McpSettings>) {
    if (settings) setSettings({ ...settings, ...values });
    setSaved(false);
    setError("");
  }

  function generateToken(setToken: (value: string) => void) {
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    setToken(
      Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join(""),
    );
    setSaved(false);
    setError("");
  }

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    apiFetch("/mcp/settings", { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const data = await readApiResponseBody<McpSettings>(response, (value) =>
          value.json(),
        );
        if (!controller.signal.aborted) setSettings(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(t(labels.mcpError));
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [labels.mcpError, t]);

  async function request(save: boolean) {
    if (save && !settings) return;
    setBusy(true);
    setSaved(false);
    setError("");
    try {
      const response = await apiFetch("/mcp/settings", {
        method: save ? "PUT" : "GET",
        headers: save ? { "Content-Type": "application/json" } : {},
        signal: AbortSignal.timeout(10000),
        body:
          save && settings
            ? JSON.stringify({
                ...(pendingToken && { new_token: pendingToken }),
                ...(pendingAdminToken && {
                  new_admin_token: pendingAdminToken,
                }),
                ...(settings.public_origin !== undefined && {
                  public_origin: settings.public_origin.trim(),
                }),
                ...(username.trim() &&
                  password && {
                    management: { username: username.trim(), password },
                  }),
                ...(clearManagement && { clear_management: true }),
                enabled: settings.enabled,
                write: settings.write,
                dns_ip: settings.dns_ip.trim(),
                dns_port: settings.dns_port,
              })
            : undefined,
      });
      if (!response.ok) {
        setError(
          t(
            response.status === 401
              ? labels.mcpUnauthorized
              : response.status === 422
                ? labels.mcpInvalidSettings
                : labels.mcpError,
          ),
        );
        return;
      }
      const data = await readApiResponseBody<McpSettings>(response, (value) =>
        value.json(),
      );
      if (
        typeof data.enabled !== "boolean" ||
        typeof data.write !== "boolean" ||
        typeof data.can_write !== "boolean" ||
        typeof data.dns_ip !== "string" ||
        !Number.isInteger(data.dns_port)
      )
        throw new Error();
      setUsername("");
      setPassword("");
      setClearManagement(false);
      setPendingAdminToken("");
      setPendingToken("");
      setSettings(data);
      setSaved(save);
    } catch {
      setError(t(labels.mcpError));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Cable className="size-5" />
          {t(labels.mcpTitle)}
        </CardTitle>
        <CardDescription>{t(labels.mcpDesc)}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <fieldset disabled={busy} className="grid min-w-0 gap-4 sm:grid-cols-2">
          <div className="space-y-2 sm:col-span-2">
            <Button
              type="button"
              variant="outline"
              disabled={!settings}
              onClick={() => generateToken(setPendingAdminToken)}
            >
              {t(labels.mcpGenerateAdmin)}
            </Button>
            {pendingAdminToken && (
              <label className="block text-sm">
                {t(labels.mcpPending)}
                <Input
                  aria-label={t(labels.mcpAdmin)}
                  className="mt-2 font-mono"
                  value={pendingAdminToken}
                  readOnly
                  autoComplete="off"
                  onFocus={(event) => event.currentTarget.select()}
                />
              </label>
            )}
          </div>
          {settings && (
            <>
              {settings.has_token !== undefined && (
                <div className="space-y-2 sm:col-span-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-medium">
                      {t(
                        settings.has_token
                          ? labels.mcpHasToken
                          : labels.mcpNoToken,
                      )}
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => generateToken(setPendingToken)}
                    >
                      {t(labels.mcpGenerate)}
                    </Button>
                  </div>
                  {pendingToken && (
                    <label className="block text-sm">
                      {t(labels.mcpPending)}
                      <Input
                        className="mt-2 font-mono"
                        value={pendingToken}
                        readOnly
                        autoComplete="off"
                        onFocus={(event) => event.currentTarget.select()}
                      />
                    </label>
                  )}
                </div>
              )}
              <label className="flex items-center justify-between gap-2 text-sm font-medium">
                {t(labels.mcpEnabled)}
                <Switch
                  checked={settings.enabled}
                  onCheckedChange={(enabled) => edit({ enabled })}
                />
              </label>
              <label className="flex items-center justify-between gap-2 text-sm font-medium">
                {t(labels.mcpWrite)}
                <Switch
                  disabled={!settings.can_write}
                  checked={settings.write}
                  onCheckedChange={(write) => edit({ write })}
                />
              </label>
              {!settings.can_write && (
                <p className="text-xs text-muted-foreground sm:col-span-2">
                  {t(labels.mcpWriteLocked)}
                </p>
              )}
              {settings.public_origin !== undefined && (
                <>
                  <label className="sm:col-span-2 text-sm font-medium">
                    {t(labels.mcpPublicOrigin)}
                    <Input
                      className="mt-2"
                      placeholder={`http://${typeof window === "undefined" ? "localhost" : window.location.hostname}:9200`}
                      value={settings.public_origin}
                      onChange={(e) => edit({ public_origin: e.target.value })}
                    />
                  </label>
                  <p className="sm:col-span-2 text-sm text-muted-foreground">
                    {t(labels.mcpManagementHelp)}
                  </p>
                  <label className="text-sm font-medium">
                    {t(labels.mcpManagementUser)}
                    <Input
                      className="mt-2"
                      autoComplete="off"
                      value={username}
                      disabled={clearManagement}
                      onChange={(e) => {
                        setUsername(e.target.value);
                        edit({});
                      }}
                    />
                  </label>
                  <label className="text-sm font-medium">
                    {t(labels.mcpManagementPassword)}
                    <Input
                      className="mt-2"
                      type="password"
                      autoComplete="new-password"
                      value={password}
                      disabled={clearManagement}
                      onChange={(e) => {
                        setPassword(e.target.value);
                        edit({});
                      }}
                    />
                  </label>
                  {settings.has_management && (
                    <label className="sm:col-span-2 flex items-center justify-between text-sm font-medium">
                      {t(labels.mcpClearManagement)}
                      <Switch
                        checked={clearManagement}
                        onCheckedChange={(checked) => {
                          setClearManagement(checked);
                          setUsername("");
                          setPassword("");
                          edit({});
                        }}
                      />
                    </label>
                  )}
                </>
              )}
              <label className="text-sm font-medium">
                {t(labels.mcpDnsIp)}
                <Input
                  className="mt-2 font-mono"
                  value={settings.dns_ip}
                  onChange={(e) => edit({ dns_ip: e.target.value })}
                />
              </label>
              <label className="text-sm font-medium">
                {t(labels.mcpDnsPort)}
                <Input
                  className="mt-2"
                  type="number"
                  min={1}
                  max={65535}
                  value={settings.dns_port || ""}
                  onChange={(e) => edit({ dns_port: Number(e.target.value) })}
                />
              </label>
            </>
          )}
        </fieldset>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            type="button"
            disabled={busy}
            onClick={() => request(false)}
          >
            {t(labels.mcpLoad)}
          </Button>
          <Button
            type="button"
            disabled={
              busy ||
              !settings ||
              Boolean(username.trim()) !== Boolean(password) ||
              (settings.enabled &&
                settings.has_token === false &&
                !pendingToken) ||
              !settings.dns_ip.trim() ||
              !Number.isInteger(settings.dns_port) ||
              settings.dns_port < 1 ||
              settings.dns_port > 65535
            }
            onClick={() => request(true)}
          >
            {t(labels.mcpSave)}
          </Button>
          {saved && (
            <span role="status" className="text-sm text-muted-foreground">
              {t(labels.mcpSaved)}
            </span>
          )}
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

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
import { WEBUI } from "@/lib/i18n";
import { useI18n } from "@/lib/i18n/provider";

interface McpSettings {
  enabled: boolean;
  write: boolean;
  can_write: boolean;
  has_token?: boolean;
  dns_ip: string;
  dns_port: number;
}

export function McpSettingsCard() {
  const { t } = useI18n();
  const labels = WEBUI.settings;
  const [endpoint, setEndpoint] = useState("http://127.0.0.1:9200/mcp");
  useEffect(() => {
    const host = window.location.hostname;
    setEndpoint(`${window.location.protocol}//${host}:9200/mcp`);
  }, []);
  const [token, setToken] = useState("");
  const [pendingToken, setPendingToken] = useState("");
  const [settings, setSettings] = useState<McpSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  function reset() {
    setPendingToken("");
    setSettings(null);
    setError("");
    setSaved(false);
  }

  function edit(values: Partial<McpSettings>) {
    if (settings) setSettings({ ...settings, ...values });
    setSaved(false);
    setError("");
  }

  function generateToken() {
    const bytes = crypto.getRandomValues(new Uint8Array(32));
    setPendingToken(Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join(""));
    setSaved(false);
    setError("");
  }

  async function request(save: boolean) {
    setBusy(true);
    setSaved(false);
    setError("");
    try {
      const url = URL.parse(endpoint);
      if (
        !url ||
        url.username ||
        url.password ||
        url.search ||
        url.hash ||
        !url.pathname.endsWith("/mcp") ||
        !(
          url.protocol === "https:" ||
          (url.protocol === "http:" &&
            (url.hostname === window.location.hostname ||
              ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)))
        )
      ) {
        setError(t(labels.mcpInvalidUrl));
        return;
      }
      const response = await fetch(new URL("settings", url), {
        method: save ? "PUT" : "GET",
        headers: {
          Authorization: `Bearer ${token}`,
          ...(save && { "Content-Type": "application/json" }),
        },
        credentials: "omit",
        redirect: "error",
        cache: "no-store",
        signal: AbortSignal.timeout(10000),
        body:
          save && settings
            ? JSON.stringify({
                ...(pendingToken && { new_token: pendingToken }),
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
                ? labels.mcpInvalidDns
                : labels.mcpError,
          ),
        );
        return;
      }
      const data: McpSettings = await response.json();
      if (
        typeof data.enabled !== "boolean" ||
        typeof data.write !== "boolean" ||
        typeof data.can_write !== "boolean" ||
        typeof data.dns_ip !== "string" ||
        !Number.isInteger(data.dns_port)
      )
        throw new Error();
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
          <label className="space-y-2 text-sm font-medium">
            {t(labels.mcpUrl)}
            <Input
              className="mt-2 font-mono"
              value={endpoint}
              onChange={(e) => {
                reset();
                setToken("");
                setEndpoint(e.target.value);
              }}
            />
          </label>
          <label className="space-y-2 text-sm font-medium">
            {t(labels.mcpAdmin)}
            <Input
              className="mt-2"
              type="password"
              autoComplete="off"
              value={token}
              onChange={(e) => {
                reset();
                setToken(e.target.value);
              }}
            />
          </label>
          {settings && (
            <>
              {settings.has_token !== undefined && (
                <div className="space-y-2 sm:col-span-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-medium">
                      {t(settings.has_token ? labels.mcpHasToken : labels.mcpNoToken)}
                    </span>
                    <Button type="button" variant="outline" onClick={generateToken}>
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
            disabled={busy || !token || !endpoint}
            onClick={() => request(false)}
          >
            {t(labels.mcpLoad)}
          </Button>
          {settings && (
            <Button
              type="button"
              disabled={
                busy ||
                (settings.enabled && settings.has_token === false && !pendingToken) ||
                !settings.dns_ip.trim() ||
                !Number.isInteger(settings.dns_port) ||
                settings.dns_port < 1 ||
                settings.dns_port > 65535
              }
              onClick={() => request(true)}
            >
              {t(labels.mcpSave)}
            </Button>
          )}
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

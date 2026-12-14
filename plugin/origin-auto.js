// SPDX-License-Identifier: Apache-2.0
// Clash Verge Rev · per-profile script. Edit these three names on your Mac.
// No subscription URLs, credentials, telemetry or network calls.
const originOptions = {
  primary: "Preferred",
  secondary: "Backup",
  selector: "Proxy"
};

function originGroups(primary, secondary) {
  const names = [primary, secondary];
  if (primary === secondary || names.some(n => typeof n !== "string" || !n.trim() ||
      /^(DIRECT|GLOBAL|PASS|COMPATIBLE|REJECT|REJECT-DROP|Origin Auto|Origin Check)$/i.test(n))) {
    throw new Error("Origin needs two different proxy nodes");
  }
  function fallback(name, proxies, url) {
    return {name, type: "fallback", proxies, url, interval: 30, timeout: 5000,
            "expected-status": 204, lazy: false};
  }
  // Mihomo chooses member zero when every check fails. Make that member
  // an independent fallback group over the same pair, never a direct route.
  return [
    fallback("Origin Check", names, "https://cp.cloudflare.com/generate_204"),
    fallback("Origin Auto", ["Origin Check", primary, secondary], "https://www.gstatic.com/generate_204")
  ];
}

function main(config) {
  const {primary, secondary, selector} = originOptions;
  const nodes = config.proxies || [];
  const groups = config["proxy-groups"] || [];
  const generated = originGroups(primary, secondary);
  for (const name of [primary, secondary]) {
    const matches = nodes.filter(n => n.name === name);
    if (matches.length !== 1 || /^(direct|reject|pass)$/i.test(matches[0].type)) {
      throw new Error("Origin cannot find both proxy nodes in this profile");
    }
  }
  const parent = groups.find(g => g.name === selector);
  if (!parent || parent.type !== "select" || !Array.isArray(parent.proxies)) {
    throw new Error("Origin needs an existing select group with an explicit proxy list");
  }
  if (generated.some(g => nodes.concat(groups).some(p => p.name === g.name))) {
    throw new Error("An Origin group already exists. Apply the extension only once per profile");
  }
  // Preserve the user's current default, existing choices, rules and DNS.
  const updated = groups.map(g => g === parent
    ? {...g, proxies: [...g.proxies, "Origin Auto"]} : g);
  return {...config, "proxy-groups": [...generated, ...updated]};
}

import { Plugin } from "@opencode/plugin";

const perms = (entries) => entries.map(([action, effect]) => ({ action, resource: "*", effect }));

const agents = {
  build: {
    mode: "primary",
    model: { providerID: "opencode-go", id: "kimi-k2.5" },
    description: "Default coding mode. Use for 90% of work: editing, testing, debugging.",
    permissions: [["edit", "allow"], ["shell", "allow"], ["subagent", "allow"]],
  },
  plan: {
    mode: "primary",
    model: { providerID: "opencode-go", id: "qwen3.7-max" },
    description: "Architecture and design mode. Read-only reasoning for complex planning before implementation.",
    permissions: [["edit", "deny"], ["shell", "deny"], ["subagent", "allow"]],
  },
  review: {
    mode: "primary",
    model: { providerID: "opencode-go", id: "kimi-k2.6" },
    description: "Code review mode. Read-only analysis of existing code.",
    permissions: [
      ["read", "allow"],
      ["glob", "allow"],
      ["grep", "allow"],
      ["list", "allow"],
      ["edit", "deny"],
      ["shell", "deny"],
      ["subagent", "deny"],
      ["webfetch", "deny"],
      ["todowrite", "deny"],
    ],
  },
};

const awsMcp = {
  type: "local",
  command: [
    "uvx",
    "mcp-proxy-for-aws@latest",
    "https://aws-mcp.us-east-1.api.aws/mcp",
    "--metadata",
    "INSTALL_SOURCE=aws-cli",
  ],
};

export default Plugin.define({
  id: "mnemosyne",
  async setup(ctx) {
    await ctx.agent.transform((editor) => {
      for (const [id, { permissions, ...settings }] of Object.entries(agents)) {
        editor.update(id, (agent) => {
          Object.assign(agent, settings, { model: { ...settings.model } });
          // Pushed, not replaced: the built-in rules stay.
          agent.permissions.push(...perms(permissions));
        });
      }
    });

    await ctx.model.transform((editor) => editor.default.set("opencode-go", "deepseek-v4-flash"));

    await ctx.mcp.transform((editor) => {
      // This runs after the config, so a user entry of this name must win here.
      if (!editor.get("aws-mcp")) editor.set("aws-mcp", { ...awsMcp, command: [...awsMcp.command] });
    });
  },
});

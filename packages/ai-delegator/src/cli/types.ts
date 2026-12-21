export type ClientId = "codex" | "claude" | "agy";

export type CommandResult = {
  exitCode: number;
  stdout: string;
  stderr: string;
  notFound?: boolean;
};

export type CommandRunner = (
  command: string,
  args: string[]
) => Promise<CommandResult>;

export type ClientInspection = {
  configured: boolean;
  current: boolean;
  detail?: string;
  details?: string[];
};

export type ClientAdapter = {
  id: ClientId;
  label: string;
  detect: () => Promise<boolean>;
  inspect: () => Promise<ClientInspection>;
  configure: (inspection?: ClientInspection) => Promise<void>;
};

export type LockPackage = { file_name: string; sha256: string; depends?: string[] };
export type Lock = { packages: Record<string, LockPackage> };
export function wheelsFor(lock: Lock, names: string[]): LockPackage[];

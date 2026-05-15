/**
 * Persistenza locale: scelte di battaglia (PG selezionati e modalità) in localStorage.
 *
 * Formato semplice JSON. Chiavi prefissate `hexTactics.*`.
 */

const KEY_LAST_SETUP = 'hexTactics.lastSetup';

export interface BattleSetup {
  presetA: string;
  presetB: string;
  modeA: 'human' | 'ai';
  modeB: 'human' | 'ai';
  /** Se presente, ignora `presetA` e usa la build custom (id valido in `hexTactics.customBuilds`). */
  customBuildIdA?: string;
  /** Se presente, ignora `presetB`. */
  customBuildIdB?: string;
  /** Difficoltà AI per fazione A (default 'easy').
   * - 'easy' = basicAi heuristic
   * - 'hard-lite' = MLP Lite 1v1 (B variant, 52K params, sync ~270KB)
   * - 'hard' = MLP Full 1v1 (197K params, sync ~770KB)
   * - 'expert' = Deep CFR ONNX (no singlefile)
   * - 'skirmish' = MLP Skirmish (Sprint 3, distillato da MAPPO, 17K params, ~93KB).
   *   Specializzato per skirmish NvN: 82-90% WR vs basic_ai in 2v2-4v4
   *   (vs Hard-lite/Hard che erano 7-13% in skirmish — +12-30x miglioramento).
   */
  aiLevelA?: 'easy' | 'hard-lite' | 'hard' | 'skirmish' | 'skirmish-1v1' | 'expert';
  /** Difficoltà AI per fazione B. */
  aiLevelB?: 'easy' | 'hard-lite' | 'hard' | 'skirmish' | 'skirmish-1v1' | 'expert';
  /**
   * Skirmish 2026-05-14: array di preset id per ciascuna faction. Se popolati,
   * sovrascrivono `presetA`/`presetB` (1v1) e schierano N unit per faction.
   * Max 10 per faction (Phase 2 target). Per 2v2 MVP: 2 entry per array.
   */
  skirmishA?: string[];
  skirmishB?: string[];
  /** Budget exp speso per faction A (informativo, per UI replay setup) */
  budgetA?: number;
  /** Budget exp speso per faction B (informativo) */
  budgetB?: number;
}

export function saveSetup(setup: BattleSetup): void {
  try {
    localStorage.setItem(KEY_LAST_SETUP, JSON.stringify(setup));
  } catch (e) {
    // ignora (storage non disponibile)
    void e;
  }
}

export function loadSetup(): BattleSetup | null {
  try {
    const s = localStorage.getItem(KEY_LAST_SETUP);
    if (!s) return null;
    return JSON.parse(s) as BattleSetup;
  } catch {
    return null;
  }
}

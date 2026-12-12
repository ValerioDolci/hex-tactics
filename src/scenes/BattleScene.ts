import Phaser from 'phaser';
import { HexBoard } from '@ui/HexBoard';
import { UnitSprite } from '@ui/UnitSprite';
import { HUD } from '@ui/HUD';
import { CombatLog } from '@ui/CombatLog';
import { ActionMenu, ActionMenuItem } from '@ui/ActionMenu';
import { DiceChoiceUI } from '@ui/DiceChoiceUI';
import { SliderChoiceUI } from '@ui/SliderChoiceUI';
import { playCombatRoll, playDiceRoll } from '@ui/DiceRollAnimation';
import { uiScale } from '@ui/uiScale';
import { HandoffOverlay } from '@ui/HandoffOverlay';
import { GameOverOverlay } from '@ui/GameOverOverlay';
import { GAME_CONFIG } from '@/config';
import { offsetToAxial } from '@core/hex/coords';
import { Unit, UnitId } from '@entities/Unit';
import { unitFromPreset, getPreset } from '@data/presets';
import { loadAllBuilds, unitFromBuild } from '@data/builds';
import { BattleSetup } from '@persistence/storage';
import { createInitialState, GameState } from '@core/state';
import { reduce, attackDiceCap, defenseDiceCap } from '@core/reducer';
import { GameEvent } from '@core/events';
import { getMaxSlancioRoll, computeDiceRecovery } from '@core/turn';
import {
  countFlatBonuses,
  countForcedExtraDice,
  countMaxDiceExtra,
  getImpedimentTotal,
  makeAttackContext,
  makeDodgeContext,
  makeParryContext,
  makeSlancioContext,
} from '@core/stats';
import { baseDistance, getBaseHexes } from '@core/hex/base';
import { reachableHexes } from '@core/hex/pathfinding';
import { hexLine } from '@core/hex/line';
import { Axial } from '@core/hex/coords';
import { getWeapon } from '@data/weapons';
import { getShield } from '@data/shields';
import { canFireRanged, computeLoS } from '@core/ranged';
import { getArmor } from '@data/armors';
import {
  aiDecideAction,
  aiDecideAttackerDice,
  aiDecideBidMovement,
  aiDecideCarica,
  aiDecideDefense,
  aiDecideTurnStart,
} from '@ai/basicAi';
import { aiDecideStudentMlp as aiDecideHardFull } from '@ai/studentMlpAi';
import { aiDecideStudentMlpLite } from '@ai/studentMlpAiLite';
import { aiDecideStudentMlpSkirmish } from '@ai/studentMlpAiSkirmish';
import { aiDecideStudentMlpSkirmish1v1 } from '@ai/studentMlpAiSkirmish1v1';
import { aiDecideStudentMlpSkirmishMaster } from '@ai/studentMlpAiSkirmishMaster';
import { aiDecideStudentMlpSkirmishMasterExt } from '@ai/studentMlpAiSkirmishMasterExt';

/**
 * Dispatch helper: ritorna l'AI MLP appropriata in base al livello.
 * - 'skirmish-master-ext' → MLP MAPPO generalist esteso (Sprint 3 Stage 5c,
 *   32K params, supporta 1v1-5v5 + asimmetrici; 1v1=97% peak)
 * - 'skirmish-master' → MLP MAPPO generalist standard (Sprint 3 Stage 5b,
 *   32K params, media 89.5% su 1v1-4v4 — meglio per skirmish standard)
 * - 'skirmish-1v1' → MLP MAPPO 1v1 (Sprint 3 Stage 4, 17K params, batte Hard
 *   Full in 1v1 con Hard al 6-7% WR; specializzato 1-2v2)
 * - 'skirmish' → MLP MAPPO multi-purpose (Sprint 3 Stage 3, miglior 4v4)
 * - 'hard-lite' → variant B (52K params, distillato 1v1)
 * - 'hard' o 'expert' → variant Full (197K params, distillato 1v1)
 */
function aiDecideHard(state: any, unitId: any, level?: 'hard-lite' | 'hard' | 'skirmish' | 'skirmish-1v1' | 'skirmish-master' | 'skirmish-master-ext' | 'expert'): any {
  if (level === 'skirmish-master-ext') return aiDecideStudentMlpSkirmishMasterExt(state, unitId);
  if (level === 'skirmish-master') return aiDecideStudentMlpSkirmishMaster(state, unitId);
  if (level === 'skirmish-1v1') return aiDecideStudentMlpSkirmish1v1(state, unitId);
  if (level === 'skirmish') return aiDecideStudentMlpSkirmish(state, unitId);
  if (level === 'hard-lite') return aiDecideStudentMlpLite(state, unitId);
  return aiDecideHardFull(state, unitId);
}
import { aiDecideExpert, preloadStudentMulti } from '@ai/studentMultiAi';
// "Hard" = MLP distillato sync dal Deep CFR multi-matchup (commit aa9d4e1, 6/5/2026).
// Il vecchio DT distillato dal PPO v14 (src/ai/dtAI*.ts) è stato rimosso col cleanup
// pre-apertura repo (non più usato dopo la sostituzione con MLP).
import { FactionId } from '@entities/Unit';
import { getScenario, TutorialScenario, TutorialStep } from '@data/tutorial';
import { TutorialOverlay } from '@ui/TutorialOverlay';
import { saveCompletion } from '@scenes/TutorialMenuScene';
import { audio } from '@utils/audio';
import { paintVellum } from '@ui/Vellum';
import { FONTS, PALETTE, factionTincture } from '@ui/theme';
import { CombatNarrationOverlay } from '@ui/CombatNarrationOverlay';
import { narrate } from '@ui/combatNarrator';
import { TeamRosterHUD } from '@ui/TeamRosterHUD';

/**
 * Scena principale di battaglia.
 *
 * M6 — UI combat MVP:
 *   - 1v1 hot-seat con 2 PG precostruiti (entrambe spada + armatura leggera)
 *   - Flusso completo: round → turno → attacco/difesa con info nascosta tramite handoff
 *   - HUD live, action menu contestuale, log scrollabile
 *   - Movimento (M7) e ranged (M8) saranno aggiunti dopo
 */
export class BattleScene extends Phaser.Scene {
  private state!: GameState;
  private board!: HexBoard;
  private unitSprites: Map<UnitId, UnitSprite> = new Map();
  private hud!: HUD;
  private log!: CombatLog;
  private menu!: ActionMenu;
  private diceUI!: DiceChoiceUI;
  private sliderUI!: SliderChoiceUI;
  private handoff!: HandoffOverlay;
  private gameOverOverlay!: GameOverOverlay;
  private narration!: CombatNarrationOverlay;
  private teamRoster!: TeamRosterHUD;

  /** Modalità di controllo per fazione (default: A umano vs B AI) */
  private controlMode: Record<FactionId, 'human' | 'ai'> = { A: 'human', B: 'ai' };
  /** Livello AI per fazione.
   * - 'easy' = basicAi heuristic
   * - 'hard-lite' = MLP Lite 1v1 (B variant, 52K params)
   * - 'hard' = MLP Full 1v1 (197K params)
   * - 'skirmish' = MLP Skirmish NvN (Sprint 3, distillato MAPPO, 17K params, 82-90% WR vs basic_ai)
   * - 'expert' = Deep CFR ONNX (no singlefile)
   */
  private aiLevel: Record<FactionId, 'easy' | 'hard-lite' | 'hard' | 'skirmish' | 'skirmish-1v1' | 'skirmish-master' | 'skirmish-master-ext' | 'expert'> = { A: 'easy', B: 'easy' };

  // Camera state (replicato da M2)
  private keys!: {
    W: Phaser.Input.Keyboard.Key;
    A: Phaser.Input.Keyboard.Key;
    S: Phaser.Input.Keyboard.Key;
    D: Phaser.Input.Keyboard.Key;
    UP: Phaser.Input.Keyboard.Key;
    DOWN: Phaser.Input.Keyboard.Key;
    LEFT: Phaser.Input.Keyboard.Key;
    RIGHT: Phaser.Input.Keyboard.Key;
    G: Phaser.Input.Keyboard.Key;
    SPACE: Phaser.Input.Keyboard.Key;
  };
  // Pan camera state RIMOSSO: la camera è fissa per evitare input mismatch UI.

  private incomingSetup?: BattleSetup;

  // === Tutorial mode ===
  private tutorialScenario?: TutorialScenario;
  private tutorialStepIdx = 0;
  private tutorialOverlay?: TutorialOverlay;
  private tutorialCompleted = false;

  constructor() {
    super({ key: 'BattleScene' });
  }

  init(data: BattleSetup | { tutorialMode?: string }): void {
    // Tutorial mode: ricevuto come { tutorialMode: scenarioId }
    if (data && (data as { tutorialMode?: string }).tutorialMode) {
      const scenarioId = (data as { tutorialMode: string }).tutorialMode;
      const scenario = getScenario(scenarioId);
      if (scenario) {
        this.tutorialScenario = scenario;
        this.tutorialStepIdx = 0;
        this.tutorialCompleted = false;
        this.controlMode = { A: scenario.modeA, B: scenario.modeB };
        // Costruisci BattleSetup compatibile per il setupGameState standard
        this.incomingSetup = {
          presetA: scenario.presetA,
          presetB: scenario.presetB,
          modeA: scenario.modeA,
          modeB: scenario.modeB,
        };
        return;
      }
    }
    // Modalità battaglia normale
    if (data && (data as Partial<BattleSetup>).presetA) {
      this.incomingSetup = data as BattleSetup;
      this.controlMode = { A: this.incomingSetup.modeA, B: this.incomingSetup.modeB };
      this.aiLevel = {
        A: this.incomingSetup.aiLevelA ?? 'easy',
        B: this.incomingSetup.aiLevelB ?? 'easy',
      };
      // Pre-carica il modello ONNX se almeno una fazione è Expert (warm-up async)
      if (this.aiLevel.A === 'expert' || this.aiLevel.B === 'expert') {
        void preloadStudentMulti();
      }
    }
  }

  create(): void {
    // Vellum + paper grain (Codex Tacticus): sotto tutto via depth -100.
    paintVellum(this, this.scale.width, this.scale.height);
    this.setupGameState();
    this.setupBoard();
    this.setupUnits();
    this.setupCamera();
    this.setupKeys();
    this.setupUI();

    // Tutorial overlay (se in tutorial mode)
    if (this.tutorialScenario) {
      this.tutorialOverlay = new TutorialOverlay(this);
      // Mostro il primo step subito (manualAdvance=true), poi al click avanzo
      this.showCurrentTutorialStep();
    }

    // Avvia la battaglia
    this.dispatch({ type: 'START_ROUND' });
    this.startCurrentTurnFlow();
  }

  /** Mostra lo step corrente del tutorial */
  private showCurrentTutorialStep(): void {
    if (!this.tutorialScenario || !this.tutorialOverlay) return;
    const step = this.tutorialScenario.steps[this.tutorialStepIdx];
    if (!step) {
      // Tutti gli step esauriti — verifica obiettivo finale
      this.checkTutorialObjective();
      return;
    }

    // Coordinate freccia in base al target
    let arrowTarget: { x: number; y: number } | undefined;
    if (step.arrow === 'action-menu') {
      arrowTarget = { x: this.scale.width - 250, y: 180 };
    } else if (step.arrow === 'dice-ui') {
      arrowTarget = { x: this.scale.width / 2, y: this.scale.height / 2 };
    } else if (typeof step.arrow === 'object' && step.arrow !== null) {
      arrowTarget = step.arrow;
    }

    // Mostra il bottone Avanti solo se NON c'è un trigger automatico
    // (se c'è un trigger, il giocatore avanza facendo l'azione del gioco — il bottone
    // sarebbe ridondante e inviterebbe a saltare l'azione).
    const showButton = !step.trigger;
    this.tutorialOverlay.show({
      text: step.text,
      arrowTarget,
      showButton,
      onAdvance: () => this.advanceTutorialStep(),
    });
  }

  /** Avanza al prossimo step del tutorial */
  private advanceTutorialStep(): void {
    if (!this.tutorialScenario) return;
    this.tutorialStepIdx++;
    this.showCurrentTutorialStep();
  }

  /** Valuta l'obiettivo finale del tutorial dopo ogni dispatch */
  private checkTutorialObjective(): void {
    if (!this.tutorialScenario || this.tutorialCompleted) return;
    const result = this.tutorialScenario.objective(this.state);
    if (result === 'success') {
      this.tutorialCompleted = true;
      saveCompletion(this.tutorialScenario.id);
      // Mostra messaggio di vittoria
      if (this.tutorialOverlay) {
        this.tutorialOverlay.show({
          text: '🎉 Scenario completato! Puoi tornare al menu tutorial per il prossimo.',
          onAdvance: () => this.scene.start('TutorialMenuScene'),
        });
      }
    } else if (result === 'fail') {
      if (this.tutorialOverlay) {
        this.tutorialOverlay.show({
          text: 'Non ci siamo. Riprova lo scenario dal menu.',
          onAdvance: () => this.scene.start('TutorialMenuScene'),
        });
      }
    }
    // pending: niente, continua
  }

  private setupGameState(): void {
    const cols = GAME_CONFIG.map.cols;
    const rows = GAME_CONFIG.map.rows;
    const midRow = Math.floor(rows / 2);
    const setup = this.incomingSetup ?? {
      presetA: 'spadaccino',
      presetB: 'arciere',
      modeA: 'human' as const,
      modeB: 'ai' as const,
    };

    // 2026-05-14 (Phase 1.6 skirmish): se `skirmishA`/`skirmishB` popolati, schiera
    // N unit per faction lungo una linea verticale alla colonna di deploy. Spacing
    // verticale = 4 esagoni (basetta 7-hex non si sovrappone). Fallback 1v1
    // standard se array assenti o vuoti.
    const skA = setup.skirmishA && setup.skirmishA.length > 0 ? setup.skirmishA : null;
    const skB = setup.skirmishB && setup.skirmishB.length > 0 ? setup.skirmishB : null;

    let unitsList: Unit[];
    if (skA && skB) {
      // Skirmish multi-unit
      const allBuilds = loadAllBuilds();
      const deployLine = (count: number): number[] => {
        // Genera N righe centrate su midRow, spacing 4
        const spacing = 4;
        const totalSpan = (count - 1) * spacing;
        const startRow = Math.max(2, Math.floor(midRow - totalSpan / 2));
        const out: number[] = [];
        for (let i = 0; i < count; i++) out.push(Math.min(rows - 3, startRow + i * spacing));
        return out;
      };
      const rowsA = deployLine(skA.length);
      const rowsB = deployLine(skB.length);
      const colA = 2;
      const colB = cols - 3;
      unitsList = [];
      for (let i = 0; i < skA.length; i++) {
        const presetId = skA[i];
        const preset = getPreset(presetId) ?? getPreset('spadaccino')!;
        const pos = offsetToAxial({ col: colA, row: rowsA[i] });
        const u = unitFromPreset(preset, 'A', pos);
        u.id = `A${i + 1}`;
        u.name = `${preset.name} ${i + 1}`;
        unitsList.push(u);
      }
      for (let i = 0; i < skB.length; i++) {
        const presetId = skB[i];
        const preset = getPreset(presetId) ?? getPreset('arciere')!;
        const pos = offsetToAxial({ col: colB, row: rowsB[i] });
        const u = unitFromPreset(preset, 'B', pos);
        u.id = `B${i + 1}`;
        u.name = `${preset.name} ${i + 1}`;
        unitsList.push(u);
      }
      void allBuilds; // custom builds non supportate in skirmish MVP
    } else {
      // 1v1 standard
      const presetA = getPreset(setup.presetA) ?? getPreset('spadaccino')!;
      const presetB = getPreset(setup.presetB) ?? getPreset('arciere')!;
      const allBuilds = loadAllBuilds();
      const customA = setup.customBuildIdA ? allBuilds.find((b) => b.id === setup.customBuildIdA) : undefined;
      const customB = setup.customBuildIdB ? allBuilds.find((b) => b.id === setup.customBuildIdB) : undefined;
      const posA = offsetToAxial({ col: 2, row: midRow });
      const posB = offsetToAxial({ col: cols - 3, row: midRow });
      const a: Unit = customA ? unitFromBuild(customA, 'A', posA) : unitFromPreset(presetA, 'A', posA);
      const b: Unit = customB ? unitFromBuild(customB, 'B', posB) : unitFromPreset(presetB, 'B', posB);
      unitsList = [a, b];
    }

    this.state = createInitialState({
      units: unitsList,
      board: { cols, rows },
      rngSeed: Math.floor(Math.random() * 1_000_000),
    });

    // Tutorial mode: applica il patch dello scenario
    if (this.tutorialScenario) {
      this.tutorialScenario.applySetup(this.state);
    }
  }

  private setupBoard(): void {
    const cols = GAME_CONFIG.map.cols;
    const rows = GAME_CONFIG.map.rows;
    const midRow = Math.floor(rows / 2);
    this.board = new HexBoard(this, {
      cols,
      rows,
      hexSize: GAME_CONFIG.map.hexSize,
      padding: GAME_CONFIG.map.padding,
      deployA: offsetToAxial({ col: 2, row: midRow }),
      deployB: offsetToAxial({ col: cols - 3, row: midRow }),
    });
    this.board.render();
  }

  private setupUnits(): void {
    const sqrt3Half = Math.sqrt(3) / 2;
    const origin = {
      x: GAME_CONFIG.map.padding + sqrt3Half * GAME_CONFIG.map.hexSize,
      y: GAME_CONFIG.map.padding + GAME_CONFIG.map.hexSize,
    };
    for (const u of Object.values(this.state.units)) {
      const sprite = new UnitSprite(this, u, GAME_CONFIG.map.hexSize, origin);
      this.unitSprites.set(u.id, sprite);
    }
  }

  private setupCamera(): void {
    const cam = this.cameras.main;
    // CAMERA TOTALMENTE FISSA. Il pan camera (drag right/middle/touch) causava
    // input mismatch sui menu UI (Phaser hit-test dipende dalla camera principale
    // anche con setScrollFactor=0). Soluzione: niente movimento camera.
    cam.setZoom(1.0);
    cam.setScroll(0, 0);
    this.game.canvas.addEventListener('contextmenu', (e) => e.preventDefault());
    this.input.mouse?.disableContextMenu();
    // NB: setupTouchGestures rimosso. Niente pan touch, niente pinch zoom.
  }

  /** True se l'ultimo touch è stato un drag-pan (legacy, ora sempre false: pan rimosso). */
  isTouchPanActive(): boolean {
    return false;
  }

  private setupKeys(): void {
    if (!this.input.keyboard) return;
    const KEY = Phaser.Input.Keyboard.KeyCodes;
    this.keys = {
      W: this.input.keyboard.addKey(KEY.W),
      A: this.input.keyboard.addKey(KEY.A),
      S: this.input.keyboard.addKey(KEY.S),
      D: this.input.keyboard.addKey(KEY.D),
      UP: this.input.keyboard.addKey(KEY.UP),
      DOWN: this.input.keyboard.addKey(KEY.DOWN),
      LEFT: this.input.keyboard.addKey(KEY.LEFT),
      RIGHT: this.input.keyboard.addKey(KEY.RIGHT),
      G: this.input.keyboard.addKey(KEY.G),
      SPACE: this.input.keyboard.addKey(KEY.SPACE),
    };
    this.keys.G.on('down', () => this.board.toggleLabels());
    this.keys.SPACE.on('down', () => {
      // Space = end turn (QoL) — usa lo stesso percorso del bottone
      if (this.state.phase === 'choosing-action') {
        this.passTurn();
      }
    });
  }

  private setupUI(): void {
    this.hud = new HUD(this, 20, 20);
    // Log: occupa la fascia bassa-sinistra; dimensioni e posizione adattive
    const logW = Math.min(420, this.scale.width * 0.45);
    const logH = Math.min(220, this.scale.height * 0.28);
    this.log = new CombatLog(this, 20, this.scale.height - logH - 20, logW, logH, 12);
    // Menu: ancorato in alto a destra. UI scale x1.4 su mobile → button width
    // s(280)=392, quindi ancoraggio dinamico per restare dentro canvas.
    const menuW = uiScale() * 280;
    this.menu = new ActionMenu(this, this.scale.width - menuW - 20, 140);
    this.diceUI = new DiceChoiceUI(this);
    this.sliderUI = new SliderChoiceUI(this);
    this.handoff = new HandoffOverlay(this);
    this.gameOverOverlay = new GameOverOverlay(this);
    this.narration = new CombatNarrationOverlay(this);
    // Team roster: posizionato sotto l'HUD principale (HUD y=20 h=152 → roster a y=190).
    // Visibile solo in skirmish (>1 unit per faction).
    this.teamRoster = new TeamRosterHUD(this, 20, 190, 280);
    this.refreshUI();

    // Listener per resize del viewport: riposiziona overlay e UI
    this.scale.on('resize', this.onResize, this);
    this.events.on(Phaser.Scenes.Events.SHUTDOWN, () => {
      this.scale.off('resize', this.onResize, this);
    });
  }

  /** Resize handler: riposiziona UI e ricrea overlay con le nuove dimensioni */
  private onResize(): void {
    // Distrugge gli overlay (le loro dimensioni dipendono dalle camera dimensions)
    this.handoff.destroy?.();
    this.diceUI.destroy?.();
    this.sliderUI.destroy?.();
    this.gameOverOverlay.destroy?.();
    this.handoff = new HandoffOverlay(this);
    this.diceUI = new DiceChoiceUI(this);
    this.sliderUI = new SliderChoiceUI(this);
    this.gameOverOverlay = new GameOverOverlay(this);
    this.narration?.destroy?.();
    this.narration = new CombatNarrationOverlay(this);

    // Riposiziona log (rimane in basso-sinistra) e menu (in alto-destra)
    const logW = Math.min(420, this.scale.width * 0.45);
    const logH = Math.min(220, this.scale.height * 0.28);
    this.log.relayout?.(20, this.scale.height - logH - 20, logW, logH);
    const menuW = uiScale() * 280;
    this.menu.setPosition(this.scale.width - menuW - 20, 140);

    // Camera: niente setBounds (vedi setupCamera per motivazione anti-offset)
    void this.cameras.main;
    this.refreshUI();
  }

  override update(_time: number, _deltaMs: number): void {
    void _deltaMs;
    // Pan camera con WASD/frecce RIMOSSO: la camera è fissa per evitare input mismatch
    // sui menu UI (Phaser hit-test dipende dalla camera principale).
  }

  /** Aggiorna UI a partire dallo state corrente */
  private refreshUI(): void {
    this.hud.update(this.state);
    this.log.update(this.state.log);
    // Highlight unit attiva (turno corrente)
    const activeId = this.state.turnOrder[this.state.currentTurnIdx];
    for (const [id, sprite] of this.unitSprites) {
      const u = this.state.units[id];
      if (u) sprite.update(u);
      sprite.setActive(this, id === activeId && u?.alive === true);
    }
    // Team roster: visibile solo in skirmish (>1 unit per faction).
    if (this.teamRoster) {
      const nA = Object.values(this.state.units).filter((u) => u.faction === 'A').length;
      const nB = Object.values(this.state.units).filter((u) => u.faction === 'B').length;
      const isSkirmish = nA > 1 || nB > 1;
      this.teamRoster.setVisible(isSkirmish);
      if (isSkirmish) this.teamRoster.update(this.state, activeId ?? null);
    }
  }

  /** Dispatch evento al reducer e aggiorna UI */
  private dispatch(event: GameEvent): void {
    const prev = this.state;
    this.state = reduce(this.state, event);
    // Audio: feedback per eventi UI specifici
    this.maybePlayAudio(event, prev, this.state);
    // Animazioni post-resolve: se phase passa da 'resolving' a 'choosing-action', cerca log nuovo per evidenze
    if (prev.phase === 'resolving' && this.state.phase === 'choosing-action' && this.state.pendingAction === undefined) {
      this.maybeShowDamageAnimations(prev, this.state);
    }
    // Popup variazione slancio per ogni unità (skip START_TURN dove lo slancio si azzera per design)
    this.maybeShowSlancioChange(prev, this.state, event.type);
    // Animazione movimento: confronta posizioni prima/dopo
    this.maybeTweenMovement(prev, this.state);
    // Narrazione: una linea asciutta-poetica per eventi rilevanti
    // (RESOLVE_COMBAT, RELOAD, MOVE, START_ROUND). Pure function in @ui/combatNarrator.
    this.maybeShowNarration(prev, this.state, event);
    this.refreshUI();
    // Tutorial: dopo ogni dispatch, verifica trigger step + obiettivo
    if (this.tutorialScenario && !this.tutorialCompleted) {
      this.checkTutorialTrigger();
      this.checkTutorialObjective();
    }
  }

  /**
   * Genera una linea di narrazione (overlay in basso sulla scena) per gli eventi
   * che meritano commento (combat, reload, movement, init swap, carica). Per
   * eventi sub-step (CHOOSE_DEFENSE, BID_MOVEMENT, ...) il narratore ritorna null.
   *
   * Hold della linea: 4.5s per i combat (più letterari), 2.5s per movement/reload.
   *
   * Soppressione: durante le fasi con popup UI attivo (DiceChoiceUI, SliderChoiceUI,
   * HandoffOverlay) sopprimiamo l'overlay per evitare sovrapposizione visiva.
   * La linea viene accodata e mostrata appena la fase torna sgombra.
   */
  private maybeShowNarration(prev: GameState, curr: GameState, event: GameEvent): void {
    if (!this.narration) return;
    // Sincronizza soppressione con fase corrente
    this.narration.setSuppressed(this.isUiPopupPhase(curr));
    try {
      const line = narrate({ prev, curr, event });
      if (!line) return;
      const hold = event.type === 'RESOLVE_COMBAT' ? 4500 : 2500;
      this.narration.show(line, hold);
      // SFX dedicati per i marker situazionali (sovrapposti al suono normale).
      if (line.markers) {
        if (line.markers.includes('first-blood')) audio.firstBlood();
        if (line.markers.includes('hp-critical')) audio.hpCritical();
      }
    } catch (e) {
      // Defensive: un crash del narratore non deve mai rompere il gameplay
      // eslint-disable-next-line no-console
      console.warn('[narrator] errore:', e);
    }
  }

  /**
   * True quando lo stato corrente ha un popup UI centrale attivo che occluderebbe
   * l'overlay narrazione. Si basa sulla phase + sul controlMode (hot-seat = handoff
   * tra umani può popparsi al cambio turno).
   */
  private isUiPopupPhase(s: GameState): boolean {
    switch (s.phase) {
      case 'turn-start': // DiceChoiceUI slancio (umano)
      case 'awaiting-impeto-transfer': // SliderChoiceUI impeto→slancio post-roll
      case 'declaring-attack': // DiceChoiceUI attacker dice
      case 'awaiting-defense': // DiceChoiceUI defense
      case 'awaiting-carica': // SliderChoiceUI carica
      case 'awaiting-attacker-bid':
      case 'awaiting-defender-bid':
        return true;
      default:
        return false;
    }
  }

  /** Audio per eventi UI: tiri dadi, inizio turno, click. */
  private maybePlayAudio(event: GameEvent, _prev: GameState, _curr: GameState): void {
    void _prev;
    void _curr;
    switch (event.type) {
      case 'START_TURN':
        audio.turn();
        break;
      case 'CHOOSE_ATTACKER_DICE':
      case 'CHOOSE_DEFENSE':
      case 'BID_MOVEMENT':
      case 'CHOOSE_CARICA':
        audio.dice();
        break;
      case 'TOGGLE_DEFENSIVE':
      case 'MOVE':
      case 'DECLARE_ATTACK':
      case 'RELOAD':
        audio.click();
        break;
      default:
        // niente
        break;
    }
  }

  /** Se una unità ha cambiato posizione tra prev e curr, lancia il tween. */
  private maybeTweenMovement(prev: GameState, curr: GameState): void {
    for (const id of Object.keys(curr.units)) {
      const before = prev.units[id]?.position;
      const after = curr.units[id]?.position;
      if (!before || !after) continue;
      if (before.q === after.q && before.r === after.r) continue;
      const sprite = this.unitSprites.get(id);
      if (!sprite) continue;
      // Fire-and-forget: il tween aggiorna `displayedPosition` durante l'animazione,
      // ma `state.units[id].position` è già la finale.
      sprite.tweenTo(this, after);
    }
  }

  /**
   * Avanza automaticamente lo step se il suo `trigger` è soddisfatto.
   * Gli step con solo `manualAdvance` (senza trigger) avanzano solo via bottone.
   */
  private checkTutorialTrigger(): void {
    if (!this.tutorialScenario) return;
    const step: TutorialStep | undefined = this.tutorialScenario.steps[this.tutorialStepIdx];
    if (!step) return;
    if (step.trigger && step.trigger(this.state)) {
      this.advanceTutorialStep();
    }
  }

  /** Heuristic: confronta HP unità prima/dopo per mostrare flash + numero danno */
  private maybeShowDamageAnimations(prev: GameState, curr: GameState): void {
    let anyHit = false;
    let anyMiss = false;
    let anyHitHard = false;
    let anyDeath = false;
    for (const id of Object.keys(curr.units)) {
      const beforeU = prev.units[id];
      const afterU = curr.units[id];
      if (!beforeU || !afterU) continue;
      const lost = beforeU.hp - afterU.hp;
      const sprite = this.unitSprites.get(id);
      if (lost > 0) {
        anyHit = true;
        if (lost >= 6) anyHitHard = true;
        if (sprite) {
          sprite.flashHit(this);
          sprite.showDamage(this, lost);
          // Screen-shake leggero proporzionale al danno (cap 12px)
          const intensity = Math.min(0.012, 0.003 + lost * 0.0015);
          this.cameras.main.shake(180, intensity);
        }
      }
      // Death animation: era vivo, ora morto
      if (beforeU.alive && !afterU.alive && sprite) {
        sprite.playDeathAnimation(this);
        anyDeath = true;
      }
    }
    // Se c'era un pendingAction risolto e nessuno ha perso HP: schivata/parata riuscita
    if (!anyHit && prev.pendingAction && !curr.pendingAction) {
      const targetId = prev.pendingAction.targetId;
      const sprite = this.unitSprites.get(targetId);
      const def = prev.pendingAction.defense?.type;
      if (sprite) {
        const txt =
          def === 'parry' ? 'PARATO' : def === 'dodge' ? 'SCHIVATO' : 'MISS';
        const color = def === 'parry' ? '#88ccff' : def === 'dodge' ? '#88ff88' : '#ffd966';
        sprite.showText(this, txt, color);
      }
      anyMiss = true;
    }
    // Audio
    if (anyDeath) audio.death();
    else if (anyHitHard) audio.hitHard();
    else if (anyHit) audio.hit();
    else if (anyMiss) audio.miss();
  }

  /**
   * Mostra delta slancio sopra ogni unità che ha cambiato slancio tra prev/curr.
   * Skippa l'evento START_TURN dove lo slancio si azzera (transfer in impeto) per
   * design — non è meaningful da mostrare come "perdita".
   */
  private maybeShowSlancioChange(prev: GameState, curr: GameState, eventType: string): void {
    if (eventType === 'START_TURN') return;
    for (const id of Object.keys(curr.units)) {
      const before = prev.units[id]?.slancio ?? 0;
      const after = curr.units[id]?.slancio ?? 0;
      if (before === after) continue;
      const sprite = this.unitSprites.get(id);
      if (!sprite) continue;
      sprite.showSlancioChange(this, after - before);
    }
  }

  /**
   * Linea/proiettile attacker → target. Per CaC: linea diretta che lampeggia.
   * Per ranged: proiettile (cerchietto luminoso) che viaggia.
   * Va chiamato PRIMA del dispatch RESOLVE_COMBAT (altrimenti se l'unità muore
   * il sprite non c'è più). Dura ~280ms in parallelo al flash danno: i due
   * insieme leggono come "attacca → colpisce".
   */
  private vfxAttackLine(attackerId: UnitId, targetId: UnitId, isRanged: boolean): void {
    const a = this.unitSprites.get(attackerId);
    const b = this.unitSprites.get(targetId);
    if (!a || !b) return;
    const p1 = a.getCenter();
    const p2 = b.getCenter();
    if (isRanged) {
      // Proiettile: pallino oro + alone
      const proj = this.add.graphics();
      proj.fillStyle(PALETTE.gold.num, 1);
      proj.fillCircle(0, 0, 5);
      proj.lineStyle(2, PALETTE.gold.num, 0.5);
      proj.strokeCircle(0, 0, 9);
      proj.x = p1.x;
      proj.y = p1.y;
      this.tweens.add({
        targets: proj,
        x: p2.x,
        y: p2.y,
        duration: 280,
        ease: 'Linear',
        onComplete: () => proj.destroy(),
      });
    } else {
      // Linea CaC: striscia oro che lampeggia 400ms
      const line = this.add.graphics();
      line.lineStyle(5, PALETTE.gold.num, 0.95);
      line.lineBetween(p1.x, p1.y, p2.x, p2.y);
      this.tweens.add({
        targets: line,
        alpha: 0,
        duration: 400,
        onComplete: () => line.destroy(),
      });
    }
  }

  /**
   * Helper: chiama vfxAttackLine leggendo attaccante/target/ranged dal pendingAction
   * corrente, poi dispatcha RESOLVE_COMBAT. Usato come sostituto dei 4 dispatch
   * RESOLVE_COMBAT per garantire che l'effetto visivo sia agganciato sempre.
   */
  private dispatchResolveCombat(): void {
    const pa = this.state.pendingAction;
    if (pa) {
      this.vfxAttackLine(pa.attackerId, pa.targetId, pa.isRanged ?? false);
    }
    const ev: GameEvent = { type: 'RESOLVE_COMBAT' };
    this.dispatch(ev);
    // Suono dadi che cadono (subito dopo il resolve)
    audio.diceFall();
    // V2: animazione dadi reale (legge dal lastResolution popolato dal reducer)
    this.playRollAnimation();
  }

  /**
   * Legge `state.lastResolution` (popolato dal reducer dopo RESOLVE_COMBAT)
   * e mostra l'animazione completa: titolo, dadi atk + def, breakdown e esito.
   */
  private playRollAnimation(): void {
    const lr = this.state.lastResolution;
    if (!lr) return;
    let title: string;
    if (lr.isRanged) {
      title = 'ATTACCO RANGED';
    } else if (lr.defenseType === 'parry') {
      title = 'ATTACCO vs PARATA';
    } else if (lr.defenseType === 'dodge') {
      title = 'ATTACCO vs SCHIVATA';
    } else {
      title = 'ATTACCO (no difesa)';
    }
    const subtitle = `${lr.attackerName} → ${lr.defenderName}`;
    void playCombatRoll(this, {
      title,
      subtitle,
      attacker: {
        name: lr.attackerName,
        dice: lr.attackerDice,
        variable: lr.attackerVariable,
        fixed: lr.attackerFixed,
        total: lr.attackerTotal,
      },
      defender: {
        name: lr.defenderName,
        dice: lr.defenderDice,
        fixed: lr.defenderFixed,
        total: lr.defenderTotal,
      },
      outcome: {
        residual: lr.residual,
        hit: lr.hit,
        rawDamage: lr.rawDamage,
        effectiveDamage: lr.effectiveDamage,
        defenseType: lr.defenseType,
      },
      centerX: this.scale.width / 2,
      topY: this.scale.height * 0.18,
    });
  }

  /**
   * Banner "Turno: <nome>" che pop-in al centro alto dello schermo a inizio turno.
   * Colore basato sulla fazione (blu A, rosso B). Auto-distrugge dopo ~1.5s.
   */
  private vfxTurnBanner(unit: Unit): void {
    const w = this.scale.width;
    const h = this.scale.height;
    const tincture = factionTincture(unit.faction);
    const t = this.add.text(w / 2, h * 0.18, `Round  —  ${unit.name}`, {
      fontFamily: FONTS.display,
      fontSize: '34px',
      color: tincture.css,
      stroke: PALETTE.vellum.css,
      strokeThickness: 5,
      fontStyle: 'italic',
    });
    t.setOrigin(0.5, 0.5);
    t.setScrollFactor(0);
    t.setAlpha(0);
    t.setScale(0.5);
    this.tweens.add({
      targets: t,
      alpha: 1,
      scale: 1.0,
      duration: 220,
      ease: 'Back.easeOut',
      onComplete: () => {
        this.tweens.add({
          targets: t,
          alpha: 0,
          duration: 700,
          delay: 1100, // hold più lungo per leggere chi gioca
          onComplete: () => t.destroy(),
        });
      },
    });
  }

  /** Entry-point del turno: applica START_TURN (con scelta slancio) e mostra menu azioni */
  private startCurrentTurnFlow(): void {
    if (this.state.phase === 'game-over') {
      this.showGameOver();
      return;
    }
    if (this.state.phase !== 'turn-start') return;

    const unitId = this.state.turnOrder[this.state.currentTurnIdx];
    const unit = this.state.units[unitId];
    if (!unit) return;

    // VFX: banner che annuncia chi sta giocando (rapido, per non rompere il pacing)
    this.vfxTurnBanner(unit);

    // Se l'unità è AI: salta handoff e gioca automaticamente
    if (this.controlMode[unit.faction] === 'ai') {
      const lv = this.aiLevel[unit.faction];
      const isHard = lv === 'hard' || lv === 'hard-lite' || lv === 'skirmish';
      let slancioN: number;
      let impetoToSlancio: number | undefined;
      if (isHard) {
        const e = aiDecideHard(this.state, unit.id, lv);
        if (e.type === 'START_TURN') {
          slancioN = e.slancioDice;
          impetoToSlancio = e.impetoToSlancio;
        } else {
          // Fallback heuristic con transfer impeto→slancio (Bug E fix)
          const dec = aiDecideTurnStart(this.state, unit.id);
          slancioN = dec.slancioDice;
          impetoToSlancio = dec.impetoToSlancio;
        }
      } else {
        // Heuristic con transfer impeto→slancio per coprire reload arco/balestra
        const dec = aiDecideTurnStart(this.state, unit.id);
        slancioN = dec.slancioDice;
        impetoToSlancio = dec.impetoToSlancio;
      }
      this.dispatch({ type: 'START_TURN', slancioDice: slancioN, impetoToSlancio });
      this.scheduleAiTurn();
      return;
    }

    // Umano: vai direttamente alla scelta dadi slancio (no schermata "Sono pronto")
    this.askSlancio();
  }

  /** Esegue il turno di un'unità AI: pianifica le azioni con un piccolo delay per leggibilità */
  private scheduleAiTurn(): void {
    if (this.state.phase !== 'choosing-action') return;
    const unitId = this.state.turnOrder[this.state.currentTurnIdx];
    const unit = this.state.units[unitId];
    if (!unit) return;
    if (this.controlMode[unit.faction] !== 'ai') return;

    // Piccolo delay per dare tempo al giocatore di vedere lo stato
    // Delay aumentato per leggibilità: l'AI è troppo veloce, il giocatore non vede cosa fa.
    this.time.delayedCall(1100, () => {
      // executeAiAction è async (per supportare livello 'expert' con ONNX). Phaser
      // delayedCall accetta callback sync ma TS permette di "fire-and-forget" una promise.
      void this.executeAiAction();
    });
  }

  private async executeAiAction(): Promise<void> {
    if (this.state.phase !== 'choosing-action') return;
    const unitId = this.state.turnOrder[this.state.currentTurnIdx];
    const unit = this.state.units[unitId];
    if (!unit) return;
    if (this.controlMode[unit.faction] !== 'ai') return;

    // Livelli AI: 'expert' (Deep CFR ONNX async) → 'hard' (MLP Full distillato) →
    // 'hard-lite' (MLP B variant, leggero) → 'easy' (heuristic).
    // Per 'expert': solo l'azione principale del turno usa ONNX; sub-fasi cadono su Full.
    const level = this.aiLevel[unit.faction];
    const isHard = level === 'hard' || level === 'hard-lite' || level === 'skirmish' || level === 'skirmish-1v1' || level === 'skirmish-master' || level === 'skirmish-master-ext' || level === 'expert';
    const isExpert = level === 'expert';
    const event = isExpert
      ? await aiDecideExpert(this.state, unit.id)
      : (isHard ? aiDecideHard(this.state, unit.id, level) : aiDecideAction(this.state, unit.id));
    // Diagnostica: aggiungi al log la decisione AI cosi è visibile durante playtest.
    // Util per capire perché AI sceglie MOVE invece di ATTACK in qualche edge case.
    const choice =
      event.type === 'DECLARE_ATTACK' ? `attack ${event.isRanged ? 'ranged' : 'mischia'}` :
      event.type === 'MOVE' ? 'muovi' :
      event.type === 'RELOAD' ? 'ricarica' :
      event.type === 'END_TURN' ? 'passa turno' :
      event.type;
    // Diagnostica estesa: per MOVE/END_TURN aggiungi distanza/reach/canAct così
    // si capisce PERCHÉ l'AI non attacca quando è "vicina" al nemico.
    let diag = '';
    if ((event.type === 'MOVE' || event.type === 'END_TURN') && unit.weapon) {
      const enemies = Object.values(this.state.units).filter(
        (u) => u.faction !== unit.faction && u.alive,
      );
      if (enemies.length > 0) {
        const w = getWeapon(unit.weapon);
        const reach = w?.range?.reach ?? 1;
        const closest = enemies.reduce((a, b) =>
          baseDistance(unit.position, a.position) < baseDistance(unit.position, b.position) ? a : b,
        );
        const dist = baseDistance(unit.position, closest.position);
        const canAct = !unit.actionTakenThisTurn && unit.dadiAzione >= 1;
        diag = ` [dist=${dist} reach=${reach} canAct=${canAct} dadi=${unit.dadiAzione} act=${unit.actionTakenThisTurn} sl=${unit.slancio}]`;
      }
    }
    this.state = {
      ...this.state,
      log: [...this.state.log, {
        round: this.state.round,
        turnUnitId: unit.id,
        message: `${unit.name}: scelta AI = ${choice}${diag}`,
      }],
    };
    // Defensive: traccia state pre-dispatch. Per MOVE rilevo loop quando il
    // movimento è completamente rifiutato (phase resta choosing-action e position invariata).
    // NB: se phase passa a awaiting-attacker-bid, NON è rifiuto — è asta in corso → processMovementPhase
    const prevPos = unit.position;
    this.dispatch(event);
    if (event.type === 'MOVE') {
      const after = this.state.units[unit.id];
      const moved = after && (after.position.q !== prevPos.q || after.position.r !== prevPos.r);
      const stillChoosingAction = this.state.phase === 'choosing-action';
      if (!moved && stillChoosingAction) {
        // MOVE rifiutato (overlap basetta / path bloccato) → AI fallback: passa turno
        this.dispatch({ type: 'END_TURN' });
        this.startCurrentTurnFlow();
        return;
      }
    }

    if (event.type === 'DECLARE_ATTACK') {
      // Defensive: se il reducer ha rifiutato l'attacco (es. AI ha proposto un attacco
      // mischia con arco — DT degenerato), phase resta 'choosing-action' e
      // pendingAction è undefined. Niente pendingAction → END_TURN per evitare loop
      // (executeAiAction continuerebbe a dispatchare CHOOSE_ATTACKER_DICE su uno
      // state inesistente, che il reducer rejecterebbe in serie).
      if (this.state.phase === 'choosing-action' && !this.state.pendingAction) {
        this.state = {
          ...this.state,
          log: [...this.state.log, {
            round: this.state.round,
            turnUnitId: unit.id,
            message: `${unit.name}: attacco rifiutato dal reducer → END_TURN (defensive)`,
          }],
        };
        this.dispatch({ type: 'END_TURN' });
        this.startCurrentTurnFlow();
        return;
      }
      // Fase 1: gestisci awaiting-carica per AI.
      if ((this.state.phase as string) === 'awaiting-carica') {
        let amount: number;
        if (isHard) {
          const e = aiDecideHard(this.state, unit.id, level);
          amount = e.type === 'CHOOSE_CARICA' ? e.amount : aiDecideCarica(this.state, unit.id);
        } else {
          amount = aiDecideCarica(this.state, unit.id);
        }
        this.dispatch({ type: 'CHOOSE_CARICA', amount });
      }
      // CHOOSE_ATTACKER_DICE: usa hard se attivo, altrimenti basic
      let diceN: number;
      if (isHard) {
        const e = aiDecideHard(this.state, unit.id, level);
        diceN = e.type === 'CHOOSE_ATTACKER_DICE' ? e.diceN : aiDecideAttackerDice(this.state, unit.id);
      } else {
        diceN = aiDecideAttackerDice(this.state, unit.id);
      }
      this.dispatch({ type: 'CHOOSE_ATTACKER_DICE', diceN });

      if (event.isRanged) {
        this.dispatchResolveCombat();
        this.afterCombat();
        this.scheduleAiTurn();
        return;
      }

      const targetId = event.targetId;
      const target = this.state.units[targetId];
      if (this.controlMode[target.faction] === 'ai') {
        const targetLv = this.aiLevel[target.faction];
        const targetHard = targetLv === 'hard' || targetLv === 'hard-lite' || targetLv === 'skirmish' || targetLv === 'skirmish-1v1' || targetLv === 'skirmish-master' || targetLv === 'skirmish-master-ext' || targetLv === 'expert';
        let defType: 'parry' | 'dodge' | 'none';
        let parryWith: 'weapon' | 'offhand' | undefined;
        let defDice: number;
        if (targetHard) {
          const e = aiDecideHard(this.state, targetId, targetLv);
          if (e.type === 'CHOOSE_DEFENSE') {
            defType = e.defenseType;
            parryWith = e.parryWith;
            defDice = e.diceN;
          } else {
            const def = aiDecideDefense(this.state, targetId);
            defType = def.defenseType;
            parryWith = def.parryWith;
            defDice = def.diceN;
          }
        } else {
          const def = aiDecideDefense(this.state, targetId);
          defType = def.defenseType;
          parryWith = def.parryWith;
          defDice = def.diceN;
        }
        this.dispatch({
          type: 'CHOOSE_DEFENSE',
          defenseType: defType,
          parryWith,
          diceN: defDice,
        });
        this.dispatchResolveCombat();
        this.afterCombat();
        this.scheduleAiTurn();
      } else {
        this.askDefense(targetId, /*resumeAiAfter=*/true);
      }
      return;
    }

    if (event.type === 'MOVE') {
      // Movimento già applicato dal dispatch; AI può ancora attaccare nello stesso turno.
      // Fase 1: il MOVE può aver aperto un'asta — processMovementPhase la risolve in cascata.
      this.processMovementPhase();
      return;
    }

    if (event.type === 'RELOAD') {
      // Ricarica già applicata; può continuare il turno (ma con meno dadi)
      this.scheduleAiTurn();
      return;
    }

    if (event.type === 'END_TURN') {
      this.startCurrentTurnFlow();
      return;
    }
  }

  private askSlancio(): void {
    const unitId = this.state.turnOrder[this.state.currentTurnIdx];
    const unit = this.state.units[unitId];
    if (!unit) return;
    const ctx = makeSlancioContext();
    // Il reducer limita i dadi a quelli disponibili dopo il recupero: la UI mostra lo stesso tetto.
    const pool = Math.min(unit.dadiAzioneMax, unit.dadiAzione + (unit.turnsPlayed === 0 ? 0 : computeDiceRecovery(unit)));
    const maxN = Math.min(2 + countMaxDiceExtra(unit.skills, ctx), pool);
    const choices = Array.from({ length: maxN + 1 }, (_, i) => i);

    // Costruisci breakdown
    const flatBonus = countFlatBonuses(unit.skills, ctx);
    const forced = countForcedExtraDice(unit.skills, ctx);
    const imp = getImpedimentTotal(unit);
    const info: string[] = [
      `Base: 0-${maxN} d6 + 2 fissi (ogni dado costa un dado azione)`,
      `Con 0 dadi lo slancio vale 2: l'agilità (D-068)`,
    ];
    if (forced > 0) info.push(`+${forced} dado/i forzati (skill)`);
    if (flatBonus > 0) info.push(`+${flatBonus} al tiro (skill)`);
    if (imp > 0) info.push(`− ${imp} impedimento`);
    info.push(`Round successivo: questo slancio si somma a impeto`);

    this.diceUI.show({
      title: `${unit.name} — Tiro slancio (1/2)`,
      subtitle: `Scegli quanti dadi tirare (0..${maxN})`,
      infoLines: info,
      choices,
      onChoose: (n) => {
        // Path roll-then-transfer (umano): dispatch START_TURN con deferTransfer=true.
        // Il reducer rolla e transiziona a 'awaiting-impeto-transfer' se ha senso,
        // altrimenti direttamente a 'choosing-action'. Lo slider userà lo slancio
        // VERO post-roll come parametro per il cap.
        this.dispatch({ type: 'START_TURN', slancioDice: n, deferTransfer: true });
        // Animazione visuale del tiro slancio (legge i dadi reali da lastSlancioRoll
        // popolato dal reducer). Skip se 0 dadi tirati o nessun roll esposto.
        const slancioRoll = this.state.lastSlancioRoll;
        const showAnim = slancioRoll && slancioRoll.dice.length > 0;
        const next = () => {
          if (this.state.phase === 'awaiting-impeto-transfer') {
            this.askImpetoTransferPostRoll();
          } else {
            this.showActionMenu();
          }
        };
        if (showAnim) {
          audio.dice();
          void playDiceRoll(this, {
            dice: slancioRoll!.dice,
            centerX: this.scale.width / 2,
            centerY: this.scale.height * 0.4,
            label: `${unit.name} — slancio: ${slancioRoll!.total}`,
            onComplete: next,
          });
        } else {
          next();
        }
      },
    });
  }

  /**
   * D-044 step 2 — slider transfer impeto→slancio dopo che il tiro è già stato
   * fatto. Cap reale = `min(unit.impeto, getMaxSlancioRoll(unit) - unit.slancio)`,
   * niente più stima conservativa pre-roll.
   *
   * Pre-condition: `state.phase === 'awaiting-impeto-transfer'`.
   */
  private askImpetoTransferPostRoll(): void {
    const unitId = this.state.turnOrder[this.state.currentTurnIdx];
    const unit = this.state.units[unitId];
    if (!unit) return;

    const maxRoll = getMaxSlancioRoll(unit);
    const headroom = Math.max(0, maxRoll - unit.slancio);
    const cap = Math.max(0, Math.min(unit.impeto, headroom));

    const info: string[] = [
      `Slancio appena tirato: ${unit.slancio}`,
      `Impeto attuale: ${unit.impeto}`,
      `Headroom slancio: ${maxRoll} − ${unit.slancio} = ${headroom}`,
      `Cap trasferibile: min(${unit.impeto}, ${headroom}) = ${cap}`,
      `(transfer 1:1 gratis, una volta a turno)`,
    ];

    if (cap === 0) {
      // Edge case: il reducer dovrebbe aver già evitato la fase, ma per sicurezza
      // chiudiamo subito senza UI.
      this.dispatch({ type: 'IMPETO_TRANSFER', amount: 0 });
      this.showActionMenu();
      return;
    }

    this.sliderUI.show({
      title: `${unit.name} — Impeto → Slancio (2/2)`,
      subtitle: `Trascina lo slider o usa −/+ (default = max disponibile)`,
      infoLines: info,
      max: cap,
      initial: cap, // default massimo: l'utente può sempre ridurre con −
      onConfirm: (m) => {
        this.dispatch({ type: 'IMPETO_TRANSFER', amount: m });
        this.showActionMenu();
      },
    });
  }

  /** Costruisce il menu azioni in base al contesto */
  private showActionMenu(): void {
    if (this.state.phase !== 'choosing-action') return;
    const unitId = this.state.turnOrder[this.state.currentTurnIdx];
    const unit = this.state.units[unitId];
    if (!unit) return;

    const items: ActionMenuItem[] = [];

    // Per M6: solo attacchi mischia su nemici adiacenti (base distance 1)
    const enemies = Object.values(this.state.units).filter(
      (u) => u.faction !== unit.faction && u.alive,
    );
    // Helper: aggiunge una voce al menu, eventualmente disabled con motivo nel label.
    const addItem = (
      baseLabel: string,
      onClick: () => void,
      disabledReason: string | null = null,
    ): void => {
      if (disabledReason) {
        items.push({ label: `${baseLabel} — ${disabledReason}`, onClick: () => {}, disabled: true });
      } else {
        items.push({ label: baseLabel, onClick });
      }
    };

    if (unit.weapon) {
      const w = getWeapon(unit.weapon);
      if (w) {
        // V2: armi ranged (archi, balestra) NON hanno reach esplicito → niente
        // attacco mischia. Le melee tutte hanno reach=1 (D-049).
        const meleeCapable = w.range?.reach != null;
        // Threat in mischia: nemico melee con slancio > 0 minaccia → ranged vietato.
        const inMeleeThreat = enemies.some((e) => {
          const d = baseDistance(unit.position, e.position);
          return d <= 1 && e.slancio > 0;
        });
        for (const enemy of enemies) {
          const dist = baseDistance(unit.position, enemy.position);
          const meleeRange = w.range?.reach ?? 0; // 0 se no melee
          // Mischia: solo per armi melee-capable
          if (meleeCapable) {
            for (let mi = 0; mi < w.attackModes.length; mi++) {
              const mode = w.attackModes[mi];
              const label = `Attacca ${enemy.name} (${w.name} · ${mode.label})`;
              let reason: string | null = null;
              if (unit.actionTakenThisTurn) reason = 'azione già usata';
              else if (unit.dadiAzione < 1) reason = 'no dadi';
              else if (dist > meleeRange) reason = `fuori portata (${dist} > ${meleeRange})`;
              addItem(
                label,
                () => this.startAttackFlow(unit.id, enemy.id, w.id, mi, mode.stat === 'either' ? undefined : mode.stat, false),
                reason,
              );
            }
          }
          // Ranged: mostra solo se arma ha capacità ranged. Bloccato se in melee threat.
          const isRangedCapable = w.range && (w.range.distance != null || w.range.throw != null);
          if (isRangedCapable) {
            const canRanged = canFireRanged(unit, enemy, w.id, this.state.units);
            for (let mi = 0; mi < w.attackModes.length; mi++) {
              const mode = w.attackModes[mi];
              const losInfo = canRanged.los;
              const labelExtra = losInfo ? ` · vis ${losInfo.visibility}/7 · dist ${losInfo.distance}` : '';
              const label = `Spara a ${enemy.name} (${w.name}${labelExtra})`;
              let reason: string | null = null;
              if (unit.actionTakenThisTurn) reason = 'azione già usata';
              else if (unit.dadiAzione < 1) reason = 'no dadi';
              else if (inMeleeThreat) reason = 'minacciato in mischia (no ranged)';
              else if (!canRanged.ok) reason = canRanged.reason ?? 'non sparabile';
              addItem(
                label,
                () => this.startAttackFlow(unit.id, enemy.id, w.id, mi, mode.stat === 'either' ? undefined : mode.stat, true),
                reason,
              );
            }
          }
        }
      }
    }

    // D-051: attacco con OFFHAND (arma o scudo) per ogni nemico in melee.
    // - Arma in offhand: usa composeAttackRoll standard (es. arciere col pugnale)
    // - Scudo in offhand: usa composeShieldAttackRoll (no dadi, solo parry.fixed)
    //   NON consentito se in stance difensiva.
    if (unit.offhand && !unit.actionTakenThisTurn) {
      const offW = getWeapon(unit.offhand);
      const offS = getShield(unit.offhand);
      for (const enemy of enemies) {
        const dist = baseDistance(unit.position, enemy.position);
        if (offW) {
          // Arma in offhand: range = reach se ce l'ha, else 0 (no melee)
          const meleeRangeOff = offW.range?.reach ?? 0;
          if (offW.range?.reach != null) {
            for (let mi = 0; mi < offW.attackModes.length; mi++) {
              const mode = offW.attackModes[mi];
              const label = `Attacca ${enemy.name} (offhand: ${offW.name} · ${mode.label})`;
              let reason: string | null = null;
              if (unit.dadiAzione < 1) reason = 'no dadi';
              else if (dist > meleeRangeOff) reason = `fuori portata (${dist} > ${meleeRangeOff})`;
              addItem(
                label,
                () => this.startAttackFlow(unit.id, enemy.id, offW.id, mi, mode.stat === 'either' ? undefined : mode.stat, false),
                reason,
              );
            }
          }
        } else if (offS) {
          // Scudo in offhand: bludgeon attack, no dadi arma, solo parry.fixed
          // D-066 (A8): valore d'attacco dello scudo; in posizione difensiva si può, ma se ne esce.
          const label = `Colpo di scudo a ${enemy.name} (${offS.name}, +${offS.attackFixedBonus} fissi)${unit.defensiveStance ? ' — esci dalla posizione difensiva' : ''}`;
          let reason: string | null = null;
          if (unit.dadiAzione < 1) reason = 'no dadi';
          else if (dist > 1) reason = `fuori portata (${dist} > 1)`;
          addItem(
            label,
            () => this.startAttackFlow(unit.id, enemy.id, offS.id, 0, undefined, false),
            reason,
          );
        }
      }
    }

    // Ricarica arma (archi, balestra)
    // Due path possibili (vedi reducer.doReload):
    //  - reloadCostSlancio: costo fisso in slancio, niente prova abilità (path NEW
    //    introdotto 2026-05-04 rev3, usato da archi e balestra)
    //  - reload: prova abilità Forza vs difficoltà (path LEGACY, oggi nessun arma lo
    //    usa esclusivamente — la balestra ha entrambi ma il NEW vince nel reducer)
    if (unit.weapon) {
      const w = getWeapon(unit.weapon);
      const r = w?.range;
      const hasReload = r != null && (r.reload != null || r.reloadCostSlancio != null);
      if (w && hasReload) {
        const useNewPath = r!.reloadCostSlancio != null;
        const label = useNewPath
          ? `Ricarica ${w.name} (costa ${r!.reloadCostSlancio} slancio, hai ${unit.slancio})`
          : `Ricarica ${w.name} (diff ${r!.reload}, Forza)`;
        let reason: string | null = null;
        if (unit.weaponLoaded) reason = 'arma già carica';
        else if (unit.actionTakenThisTurn) reason = 'azione già usata';
        else if (useNewPath && unit.slancio < r!.reloadCostSlancio!) {
          reason = `slancio insufficiente (servono ${r!.reloadCostSlancio}, hai ${unit.slancio})`;
        } else if (!useNewPath && unit.dadiAzione < 1) reason = 'no dadi';
        addItem(label, () => this.startReloadFlow(unit.id), reason);
      }
    }

    // Movimento: range = slancio + freeHex
    const freeHex = unit.hexMovedThisTurn === 0 ? 1 : 0;
    const moveRange = unit.slancio + freeHex;
    {
      const label = `Muovi (range ${moveRange}, slancio ${unit.slancio}${freeHex ? ' +1 gratis' : ''})`;
      const reason = moveRange === 0 ? 'no slancio' : null;
      addItem(label, () => this.startMoveMode(unit.id), reason);
    }

    // Posizione difensiva (solo se ha scudo offhand)
    if (unit.offhand) {
      const offShield = getShield(unit.offhand);
      if (offShield) {
        const label = unit.defensiveStance
          ? `🛡 Esci posizione difensiva (${offShield.name})`
          : `🛡 Posizione difensiva (${offShield.name}: imp ×2, RD ×2)`;
        const reason = unit.defensiveToggledThisTurn ? 'già toggled questo turno' : null;
        addItem(label, () => {
          this.dispatch({ type: 'TOGGLE_DEFENSIVE', unitId: unit.id });
          this.startCurrentTurnFlow();
        }, reason);
      }
    }

    items.push({
      label: 'Passa turno (Spazio)',
      onClick: () => this.passTurn(),
    });

    this.menu.setItems(items);
  }

  /** Esegue il passa turno in modo robusto: pulisce overlay/move-mode, dispatch END_TURN, avvia next */
  private passTurn(): void {
    // Cleanup difensivo: nessun overlay residuo, niente move mode
    this.handoff.hide();
    this.diceUI.hide();
    this.board.clearHighlightedMove(); this.board.clearHighlightedThreat();
    this.board.setExternalClickHandler(null);
    // Svuota menu per evitare doppi click
    this.menu.setItems([]);

    this.dispatch({ type: 'END_TURN' });
    // eslint-disable-next-line no-console
    console.info('[BattleScene] Post END_TURN: phase=', this.state.phase, 'turnIdx=', this.state.currentTurnIdx);
    this.startCurrentTurnFlow();
  }

  /**
   * Avvia la ricarica dell'arma (path costo-slancio: archi e balestra).
   * Niente popup di scelta — costo fisso, auto-dispatch. La conferma è il click
   * sul bottone del menu azioni, che già mostra "costa N slancio, hai Y".
   *
   * NB: il reducer (`doReload`) ha ancora il path LEGACY per `weapon.range.reload`
   * (prova abilità Forza vs difficoltà), ma nessun'arma attuale lo usa esclusivamente
   * (la balestra ha sia `reload` che `reloadCostSlancio` ma il path costo-slancio
   * vince). Se in futuro si reintroduce un'arma con prova abilità pura, va aggiunto
   * un branch UI qui.
   */
  private startReloadFlow(unitId: UnitId): void {
    const unit = this.state.units[unitId];
    if (!unit || !unit.weapon) return;
    const weapon = getWeapon(unit.weapon);
    if (!weapon?.range?.reloadCostSlancio) return;
    this.dispatch({ type: 'RELOAD', unitId: unit.id, diceN: 0 });
    this.showActionMenu();
  }

  /** Modalità movimento: highlight raggiungibili, click per selezionare destinazione */
  private startMoveMode(unitId: UnitId): void {
    const unit = this.state.units[unitId];
    if (!unit) return;

    // Calcola blocked: hex coperti da basette di altre unità vive.
    const blocked = new Set<string>();
    for (const other of Object.values(this.state.units)) {
      if (other.id === unit.id || !other.alive) continue;
      for (const h of getBaseHexes(other.position)) blocked.add(`${h.q},${h.r}`);
    }
    const passable = (h: Axial) => !blocked.has(`${h.q},${h.r}`);

    // Range = slancio + (1 se non ho ancora mosso questo turno, altrimenti 0)
    const freeHex = unit.hexMovedThisTurn === 0 ? 1 : 0;
    const reachable = reachableHexes(unit.position, unit.slancio + freeHex, { passable });

    // Filtra: highlight solo hex DAVVERO raggiungibili = basetta destinazione non
    // overlap + path intero (hexLine) senza step in overlap. Cosi il giocatore
    // NON vede hex gialli "trappola" che il reducer poi rifiuta.
    const baseOverlap = (h: Axial): boolean => {
      for (const bh of getBaseHexes(h)) {
        if (blocked.has(`${bh.q},${bh.r}`)) return true;
      }
      return false;
    };
    const pathClear = (to: Axial): boolean => {
      const line = hexLine(unit.position, to);
      for (let i = 1; i < line.length; i++) {
        if (baseOverlap(line[i])) return false;
      }
      return true;
    };
    const reachHexes: Axial[] = [];
    for (const r of reachable.values()) {
      if (r.hex.q === unit.position.q && r.hex.r === unit.position.r) continue;
      if (baseOverlap(r.hex)) continue;
      if (!pathClear(r.hex)) continue;
      reachHexes.push(r.hex);
    }
    // Re-build set di hex validi (per check al click)
    const validKeys = new Set(reachHexes.map((h) => `${h.q},${h.r}`));
    this.board.setHighlightedMove(reachHexes);

    // Zone di minaccia: hex entro reach (>= 1) di nemici eligibili con slancio>0
    // e arma melee. Regola V2 universale: tutte le armi melee triggerano l'asta.
    // L'utente vede in rosso/arancio dove rischia di entrare in asta.
    const threatHexes: Axial[] = [];
    for (const other of Object.values(this.state.units)) {
      if (other.id === unit.id || !other.alive) continue;
      if (other.faction === unit.faction) continue;
      if (other.slancio <= 0) continue;
      if (!other.weapon) continue;
      const w = getWeapon(other.weapon);
      // D-061 (A1): ogni arma da mischia (portata ≥ 1), distanza basetta-basetta come il reducer
      if (!w || !w.range || w.range.reach == null || w.range.reach < 1) continue;
      const reach = w.range.reach;
      const otherPos = other.position;
      const inThreatRange = reachHexes.filter((h) => baseDistance(otherPos, h) <= reach);
      threatHexes.push(...inThreatRange);
    }
    this.board.setHighlightedThreat(threatHexes);
    this.menu.setItems([
      {
        label: 'Annulla movimento',
        onClick: () => {
          this.board.clearHighlightedMove(); this.board.clearHighlightedThreat();
          this.board.setExternalClickHandler(null);
          this.showActionMenu();
        },
      },
    ]);

    this.board.setExternalClickHandler((hex) => {
      if (hex === null) return;
      const k = `${hex.q},${hex.r}`;
      // Solo hex evidenziati (già filtrati per overlap basetta + path)
      if (!validKeys.has(k)) return;

      this.dispatch({ type: 'MOVE', unitId: unit.id, targetHex: hex });
      this.board.clearHighlightedMove(); this.board.clearHighlightedThreat();
      this.board.setExternalClickHandler(null);
      // Fase 1: il dispatch può aver portato in awaiting-attacker-bid (zona di controllo).
      this.processMovementPhase();
    });
  }

  /** Sequenza completa di un attacco: dichiara → (carica?) → attaccante dadi → difensore dadi → resolve */
  private startAttackFlow(
    attackerId: UnitId,
    targetId: UnitId,
    weaponId: string,
    modeIdx: number,
    chosenStat: 'forza' | 'agilità' | 'volontà' | undefined,
    isRanged: boolean,
  ): void {
    this.menu.setItems([]); // pulisce per non confondere
    this.dispatch({
      type: 'DECLARE_ATTACK',
      attackerId,
      targetId,
      weaponId,
      attackModeIdx: modeIdx,
      chosenStat,
      isRanged,
    });

    // Fase 1: se il reducer è entrato in awaiting-carica, mostra prima la scelta carica.
    if (this.state.phase === 'awaiting-carica') {
      this.askCarica(attackerId, () =>
        this.askAttackerDice(attackerId, targetId, weaponId, modeIdx, chosenStat, isRanged),
      );
      return;
    }

    this.askAttackerDice(attackerId, targetId, weaponId, modeIdx, chosenStat, isRanged);
  }

  /** Step di scelta dadi attaccante. Estratto da startAttackFlow per essere richiamabile dopo askCarica. */
  private askAttackerDice(
    attackerId: UnitId,
    targetId: UnitId,
    weaponId: string,
    modeIdx: number,
    chosenStat: 'forza' | 'agilità' | 'volontà' | undefined,
    isRanged: boolean,
  ): void {
    const attacker = this.state.units[attackerId];
    const target = this.state.units[targetId];
    // Può essere uno scudo (colpo di scudo): prima qui `getWeapon(id)!` rompeva la UI.
    const weapon = getWeapon(weaponId);
    const shield = weapon ? undefined : getShield(weaponId);
    const mode = weapon?.attackModes[modeIdx];
    const ctx = weapon ? makeAttackContext(weaponId, weapon.category, chosenStat) : makeAttackContext(weaponId, shield!.category);
    // D-064 (A4, A6): stesso tetto del motore — 2 + skill, +1 se il modo è a 2 mani, entro i dadi azione.
    const maxN = attackDiceCap(attacker, weaponId, modeIdx, chosenStat);
    const minN = Math.min(1, maxN);
    const choices: number[] = [];
    for (let i = minN; i <= maxN; i++) choices.push(i);

    // Breakdown bonus al tiro
    const flat = countFlatBonuses(attacker.skills, ctx);
    const forced = countForcedExtraDice(attacker.skills, ctx);
    const imp = getImpedimentTotal(attacker);
    const carica = this.state.pendingAction?.caricaAmount ?? 0;
    const info: string[] = [
      weapon && mode ? `Arma: ${weapon.name} — ${mode.label}${mode.isTwoHanded ? ' (2 mani: +1 dado)' : ''}` : `Colpo di scudo: ${shield!.name}`,
      `Tiro PG: 1-${maxN} d6 + 2 fissi  (pool dadi: ${attacker.dadiAzione})`,
      weapon && mode
        ? `Bonus arma: ${mode.diceVariable > 0 ? `+${mode.diceVariable}d6 ` : ''}+${mode.fixedBonus} fissi`
        : `Bonus scudo: +${shield!.attackFixedBonus} fissi`,
    ];
    if (forced > 0) info.push(`+${forced} dado/i forzati (skill)`);
    if (flat > 0) info.push(`+${flat} al tiro (skill)`);
    if (imp > 0) info.push(`− ${imp} impedimento`);
    if (carica > 0) info.push(`+${carica} bonus carica`);

    // RANGED: aggiungo i numeri concreti di tutti i termini specifici ranged
    // (formula da composeRangedAttackRoll in core/ranged.ts:130)
    if (isRanged) {
      const los = computeLoS(attacker, target, this.state.units);
      const N = weapon?.range?.rangedDivisor ?? 3;
      const distMalus = Math.floor(los.distance / N);
      const targetSlancio = target.slancio;
      const moveMalus = attacker.hexMovedThisTurn ?? 0;
      let shieldMalus = 0;
      if (target.offhand) {
        const sh = getShield(target.offhand);
        if (sh) shieldMalus = sh.parry.fixed * (target.defensiveStance ? 2 : 1);
      }
      let armorRD = 0;
      if (target.armor) {
        const arm = getArmor(target.armor);
        if (arm) armorRD = arm.damageReduction;
      }
      info.push('— Modificatori ranged —');
      info.push(`+ ${los.visibility} visibilità (LoS 0-7)`);
      if (distMalus > 0) info.push(`− ${distMalus} distanza (⌊${los.distance}/${N}⌋, N_arma=${N})`);
      if (targetSlancio > 0) info.push(`− ${targetSlancio} slancio target`);
      if (shieldMalus > 0) {
        const sh = getShield(target.offhand!);
        const stanceTag = target.defensiveStance ? ' ×2 difensiva' : '';
        info.push(`− ${shieldMalus} scudo passivo target (${sh!.name}${stanceTag})`);
      }
      if (armorRD > 0) {
        const arm = getArmor(target.armor!);
        info.push(`− ${armorRD} RD armatura target (${arm!.name})`);
      }
      if (moveMalus > 0) info.push(`− ${moveMalus} hex mossi questo turno (kite penalty)`);
    }

    this.diceUI.show({
      title: `${attacker.name} attacca ${target.name}`,
      subtitle: `${isRanged ? 'Tiro a distanza' : 'Mischia'} — scegli i dadi PG (${minN}..${maxN})`,
      infoLines: info,
      choices,
      onChoose: (n) => {
        this.dispatch({ type: 'CHOOSE_ATTACKER_DICE', diceN: n });
        if (isRanged) {
          this.dispatchResolveCombat();
          this.afterCombat();
          return;
        }
        // Mischia: difensore decide. Se è AI, scegli auto e risolvi.
        const target2 = this.state.units[targetId];
        if (target2 && this.controlMode[target2.faction] === 'ai') {
          const tlv = this.aiLevel[target2.faction];
          const isHard = tlv === 'hard' || tlv === 'hard-lite' || tlv === 'skirmish' || tlv === 'skirmish-1v1' || tlv === 'skirmish-master' || tlv === 'skirmish-master-ext' || tlv === 'expert';
          let defType: 'parry' | 'dodge' | 'none';
          let parryWith: 'weapon' | 'offhand' | undefined;
          let defDice: number;
          if (isHard) {
            const e = aiDecideHard(this.state, targetId, tlv);
            if (e.type === 'CHOOSE_DEFENSE') {
              defType = e.defenseType;
              parryWith = e.parryWith;
              defDice = e.diceN;
            } else {
              const def = aiDecideDefense(this.state, targetId);
              defType = def.defenseType;
              parryWith = def.parryWith;
              defDice = def.diceN;
            }
          } else {
            const def = aiDecideDefense(this.state, targetId);
            defType = def.defenseType;
            parryWith = def.parryWith;
            defDice = def.diceN;
          }
          this.dispatch({
            type: 'CHOOSE_DEFENSE',
            defenseType: defType,
            parryWith,
            diceN: defDice,
          });
          this.dispatchResolveCombat();
          this.afterCombat();
          return;
        }
        // Difensore umano: scelta manuale immediata
        this.askDefense(targetId);
      },
    });
  }

  /**
   * Fase 1 — Carica: l'attaccante decide il bonus carica (0..min(delta_dist, slancio)).
   * Se attaccante AI: scelta automatica + dispatch + onContinue.
   * Se umano: DiceChoiceUI.
   */
  private askCarica(attackerId: UnitId, onContinue: () => void): void {
    const u = this.state.units[attackerId];
    const pa = this.state.pendingAction;
    if (!u || !pa) {
      // Stato corrotto: prosegui comunque
      this.dispatch({ type: 'CHOOSE_CARICA', amount: 0 });
      onContinue();
      return;
    }
    const target = this.state.units[pa.targetId];
    if (!target || !u.positionAtTurnStart) {
      this.dispatch({ type: 'CHOOSE_CARICA', amount: 0 });
      onContinue();
      return;
    }
    const dStart = baseDistance(u.positionAtTurnStart, target.position);
    const dNow = baseDistance(u.position, target.position);
    const delta = Math.max(0, dStart - dNow);
    const maxC = Math.max(0, Math.min(delta, u.slancio));

    if (this.controlMode[u.faction] === 'ai') {
      const amount = aiDecideCarica(this.state, attackerId);
      this.dispatch({ type: 'CHOOSE_CARICA', amount });
      onContinue();
      return;
    }

    // Edge case: maxC=0 (slancio=0 o delta=0). Skip UI, dispatch 0 e prosegui.
    if (maxC <= 0) {
      this.dispatch({ type: 'CHOOSE_CARICA', amount: 0 });
      onContinue();
      return;
    }

    const choices: number[] = [];
    for (let i = 0; i <= maxC; i++) choices.push(i);
    const info: string[] = [
      `Hex avvicinati: ${delta} (max bonus carica)`,
      `Slancio attuale: ${u.slancio}`,
      `Ogni punto carica = +1 alla fissa atk e −1 slancio`,
    ];

    this.diceUI.show({
      title: `${u.name} — Carica`,
      subtitle: `Scegli bonus carica (0..${maxC})`,
      infoLines: info,
      choices,
      onChoose: (n) => {
        this.dispatch({ type: 'CHOOSE_CARICA', amount: n });
        onContinue();
      },
    });
  }

  /**
   * Fase 1 — Asta movimento: orchestratore chiamato dopo MOVE o BID_MOVEMENT.
   * - awaiting-attacker-bid → askAttackerBid (umano o AI)
   * - awaiting-defender-bid → askDefenderBid (con handoff se atk era umano)
   * - choosing-action → showActionMenu o scheduleAiTurn (se è il turno di un'AI)
   * - altri stati → no-op (gestito altrove)
   */
  private processMovementPhase(): void {
    if (this.state.phase === 'awaiting-attacker-bid') {
      this.askAttackerBid();
      return;
    }
    if (this.state.phase === 'awaiting-defender-bid') {
      this.askDefenderBid();
      return;
    }
    if (this.state.phase === 'choosing-action') {
      const unitId = this.state.turnOrder[this.state.currentTurnIdx];
      const unit = this.state.units[unitId];
      if (unit && this.controlMode[unit.faction] === 'ai') {
        this.scheduleAiTurn();
        return;
      }
      this.showActionMenu();
      return;
    }
    // game-over: nothing to do
    if (this.state.phase === 'game-over') {
      this.showGameOver();
    }
  }

  /** Asta — l'attaccante punta privatamente. Dopo dispatch, passa a defender bid. */
  private askAttackerBid(): void {
    audio.biddingStart(); // suono apertura asta
    const mip = this.state.moveInProgress;
    if (!mip) return;
    const atk = this.state.units[mip.unitId];
    if (!atk) return;

    if (this.controlMode[atk.faction] === 'ai') {
      const amount = aiDecideBidMovement(this.state, atk.id);
      this.dispatch({ type: 'BID_MOVEMENT', amount });
      this.processMovementPhase();
      return;
    }

    // Edge case: slancio=0 → unica scelta possibile = 0. Auto-dispatch.
    if (atk.slancio <= 0) {
      this.dispatch({ type: 'BID_MOVEMENT', amount: 0 });
      this.processMovementPhase();
      return;
    }

    const def = mip.defenderId ? this.state.units[mip.defenderId] : null;
    const maxB = Math.max(0, atk.slancio - 1); // D-052: 1 slancio resta per il passo
    const choices: number[] = [];
    for (let i = 0; i <= maxB; i++) choices.push(i);

    this.diceUI.show({
      title: `${atk.name} — Asta movimento (attaccante)`,
      subtitle: `Tenta di passare la zona di controllo${def ? ` di ${def.name}` : ''}. Puntata 0..${maxB}`,
      infoLines: [
        `Slancio attuale: ${atk.slancio}`,
        `Vince chi punta più alto; a parità vince il difensore (D-052).`,
        `Paghi 1 slancio per il passo + la tua puntata; il difensore paga la sua.`,
        `La tua scelta resta privata fino alla rivelazione.`,
      ],
      choices,
      onChoose: (n) => {
        this.dispatch({ type: 'BID_MOVEMENT', amount: n });
        this.processMovementPhase();
      },
    });
  }

  /** Asta — il difensore punta. Se atk era umano, mostra handoff per privacy. */
  private askDefenderBid(): void {
    const mip = this.state.moveInProgress;
    if (!mip || !mip.defenderId) return;
    const def = this.state.units[mip.defenderId];
    const atk = this.state.units[mip.unitId];
    if (!def || !atk) return;

    if (this.controlMode[def.faction] === 'ai') {
      const amount = aiDecideBidMovement(this.state, def.id);
      this.dispatch({ type: 'BID_MOVEMENT', amount });
      this.processMovementPhase();
      return;
    }

    // Edge case: difensore senza slancio → puntata forzata a 0.
    if (def.slancio <= 0) {
      this.dispatch({ type: 'BID_MOVEMENT', amount: 0 });
      this.processMovementPhase();
      return;
    }

    const showBidUI = () => {
      const maxB = def.slancio;
      const choices: number[] = [];
      for (let i = 0; i <= maxB; i++) choices.push(i);
      this.diceUI.show({
        title: `${def.name} — Asta movimento (difensore)`,
        subtitle: `${atk.name} prova ad attraversare. Puntata 0..${maxB}`,
        infoLines: [
          `Slancio attuale: ${def.slancio}`,
          `Vince chi punta più alto; a parità vinci tu (difensore, D-052).`,
          `Paghi la tua puntata; chi passa paga 1 + la sua.`,
        ],
        choices,
        onChoose: (n) => {
          this.dispatch({ type: 'BID_MOVEMENT', amount: n });
          this.processMovementPhase();
        },
      });
    };

    const atkWasHuman = this.controlMode[atk.faction] === 'human';
    if (atkWasHuman) {
      this.handoff.show(
        `Passa il controllo a ${def.name}`,
        `${atk.name} ha scelto la propria puntata in segreto. Tocca a te decidere se difendere la zona di controllo.`,
        showBidUI,
      );
    } else {
      showBidUI();
    }
  }

  private askDefense(targetId: UnitId, resumeAiAfter = false): void {
    const target = this.state.units[targetId];
    if (!target) return;
    const pa = this.state.pendingAction;
    const attacker = pa ? this.state.units[pa.attackerId] : null;
    const attackerWeapon = pa ? getWeapon(pa.weaponId) : null;

    // Tipi di difesa disponibili
    const defenseTypes: Array<{ label: string; type: 'parry' | 'dodge' | 'none'; parryWith?: 'weapon' | 'offhand' }> = [];
    defenseTypes.push({ label: 'Schivata', type: 'dodge' });

    if (target.weapon) {
      const w = getWeapon(target.weapon);
      if (w && w.parry !== null) {
        defenseTypes.push({ label: `Parata (${w.name})`, type: 'parry', parryWith: 'weapon' });
      }
    }
    if (target.offhand) {
      const w = getWeapon(target.offhand);
      const sh = getShield(target.offhand);
      if (w && w.parry !== null) {
        defenseTypes.push({ label: `Parata (${w.name})`, type: 'parry', parryWith: 'offhand' });
      } else if (sh) {
        defenseTypes.push({ label: `Parata (${sh.name})`, type: 'parry', parryWith: 'offhand' });
      }
    }
    defenseTypes.push({ label: 'Niente difesa', type: 'none' });
    // D-064 (A4): senza dadi azione niente difesa attiva. D-067 (A11): parare fa uscire dalla posizione difensiva.
    if (target.dadiAzione < 1) defenseTypes.splice(0, defenseTypes.length - 1);
    if (target.defensiveStance) for (const d of defenseTypes) if (d.type === 'parry') d.label += ' — esci dalla posizione difensiva';

    const items: ActionMenuItem[] = defenseTypes.map((d) => ({
      label: d.label,
      onClick: () => {
        if (d.type === 'none') {
          this.dispatch({ type: 'CHOOSE_DEFENSE', defenseType: 'none', diceN: 0 });
          this.dispatchResolveCombat();
          this.afterCombat();
          if (resumeAiAfter) this.scheduleAiTurn();
          return;
        }
        // Box scelta dadi con info sul tiro difensivo
        const ctx = d.type === 'dodge'
          ? makeDodgeContext()
          : makeParryContext(
              d.parryWith === 'weapon' ? target.weapon! : target.offhand!,
              (d.parryWith === 'weapon'
                ? getWeapon(target.weapon!)?.category
                : (getWeapon(target.offhand!)?.category ?? getShield(target.offhand!)?.category))!,
            );
        const maxN = defenseDiceCap(target, d.type, d.parryWith); // D-064: +1 con arma a 2 mani
        const minN = Math.min(1, maxN);
        const choices: number[] = [];
        for (let i = minN; i <= maxN; i++) choices.push(i);

        // Bonus tiro difensivo
        const flat = countFlatBonuses(target.skills, ctx);
        const forced = countForcedExtraDice(target.skills, ctx);
        const imp = getImpedimentTotal(target);
        const info: string[] = [];
        if (attacker && attackerWeapon) {
          // Privacy: NON mostrare quanti dadi ha scelto l'attaccante (regola "scelte simultanee private")
          info.push(`Attacco: ${attacker.name} con ${attackerWeapon.name}`);
          info.push('');
        }
        info.push(`${d.type === 'dodge' ? 'Schivata' : 'Parata'}: 1-${maxN} d6 + 2 fissi`);
        if (d.type === 'parry') {
          // Aggiungi bonus arma/scudo
          const itemId = d.parryWith === 'weapon' ? target.weapon! : target.offhand!;
          const wp = getWeapon(itemId);
          const sh = getShield(itemId);
          const ps = wp?.parry ?? sh?.parry;
          if (ps) {
            info.push(`Bonus ${wp?.name ?? sh?.name}: ${ps.dice > 0 ? `+${ps.dice}d6 ` : ''}+${ps.fixed} fissi`);
          }
        }
        if (forced > 0) info.push(`+${forced} dado/i forzati (skill)`);
        if (flat > 0) info.push(`+${flat} al tiro (skill)`);
        if (imp > 0) info.push(`− ${imp} impedimento`);
        info.push('');
        info.push(d.type === 'dodge'
          ? 'Schivata: morde solo i DADI dell\'attaccante'
          : 'Parata: morde l\'intero tiro dell\'attaccante');

        this.diceUI.show({
          title: `${target.name} — ${d.label}`,
          subtitle: `Scegli i dadi (${minN}..${maxN})`,
          infoLines: info,
          choices,
          onChoose: (n) => {
            this.dispatch({ type: 'CHOOSE_DEFENSE', defenseType: d.type, parryWith: d.parryWith, diceN: n });
            this.dispatchResolveCombat();
            this.afterCombat();
            if (resumeAiAfter) this.scheduleAiTurn();
          },
        });
      },
    }));
    this.menu.setItems(items);
  }

  private afterCombat(): void {
    // Cleanup overlay residui
    this.handoff.hide();
    this.diceUI.hide();
    if (this.state.phase === 'game-over') {
      this.showGameOver();
      return;
    }
    // Torna al menu azioni del giocatore corrente
    this.showActionMenu();
  }

  /** Mostra l'overlay di fine partita (non-opaco) e svuota il menu azioni; il log resta visibile. */
  private showGameOver(): void {
    if (!this.state.winner) return;
    // Pulisce menu/handoff/dice per non lasciare residui
    this.menu.setItems([]);
    this.handoff.hide();
    this.diceUI.hide();
    this.board.clearHighlightedMove(); this.board.clearHighlightedThreat();
    this.board.setExternalClickHandler(null);

    // Audio: vittoria/sconfitta in base al vincitore.
    // Per "humanvs AI" semplifichiamo: se il vincitore è 'A' (default human) → vittoria.
    if (this.state.winner === 'A') audio.victory();
    else if (this.state.winner === 'B') audio.defeat();

    this.gameOverOverlay.show(this.state.winner, () => {
      this.scene.start('MainMenuScene');
    });
  }
}

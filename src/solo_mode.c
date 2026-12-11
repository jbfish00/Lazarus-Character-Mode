/* Solo Mode for Pokemon Lazarus v2.0 (pokeemerald-expansion 1.9.4 binary), 2026-12-05.
 *
 * Rulings: ../../game_plans/SOLO_MODE_PLAN.md section 0. Pick one Pokemon by national dex number, get it at Lv5, and
 * only its family battles. Lazarus picks characters by typing a code at the Acrisia University desk, so Solo Mode is a
 * code too: SOLO<number> (SOLO26, SOLO1025; hack-only species SOLOX1..). The number's forms then come up as a list (the
 * engine's dynamic multichoice), and the choice is given at Lv5 through the hack's own give (CM_GiveMonNativeGated).
 * Battles = Radical Red / Glazed's design: every battle gets a family-only COPY of the party, merged back by slot map.
 *
 * Hooks (tools/inject_character_mode.py "Solo Mode"). The Character Mode shim (src/character_mode.c) is NOT changed: Solo
 * takes over hook WORDS that point at the shim and calls the shim's function from its own, so the CM_NO_SOLO build is
 * the previous release byte for byte and the shim's checkers see the shim they pin.
 *  - every CB2_InitBattle pool word (10) -> CM_CB2_InitBattle: the original, then the family copy (the trainer's double
 *    flag is ORed in inside CB2_InitBattleInternal, which the original has already run);
 *  - HandleEndTurn_FinishBattle's `gBattleMainFunc = FreeResetData_ReturnToOvOrDoEvolutions` pool word (0x08087764,
 *    seen live: the last value before ReturnFromBattleToOverworld) -> CM_SoloFinishBattle;
 *  - gSpecials[0x222] (the desk's code matcher) CM_CheatDispatchHook -> CM_SoloDispatch (CM's matcher, then SOLO<n>);
 *  - the catch-odds veneer's literal CM_CatchOddsStub -> CM_SoloCatchOddsStub (sure catch, ruling 6);
 *  - the catch / gift trampoline's literal CM_GiveMonToPlayerGated -> CM_SoloGiveGate, and the 112 native-give
 *    `callnative` operands CM_GiveMonNativeGated -> CM_SoloGiveNative (gifts to the PC, ruling 9);
 *  - the desk switch's branch-0 pointer (CM's confirm script) -> the Solo pre-script, which goes on to CM's script.
 * State: VAR_SOLO = species (0 = off; Character Mode's flag wins). VAR_SOLO_HI/LO = the battle copy for one battle
 * (VAR_SOLO_HI also carries the picked number's index from the code to the form list).
 * Free in the base ROM's map walk (intake/tools/exp_locate.py flag/var audit, rerun 2026-12-05: 682 maps, 11052 script
 * entries; the run 0x40DD-0x40E5; CM owns 0x40E0/1/4): VAR_SOLO 0x40E2, VAR_SOLO_HI 0x40E3, VAR_SOLO_LO 0x40E5.
 *
 * Ruling 5 (the chosen Pokemon REPLACES the starter): Lazarus gives its starter (the 9-starter picker) before the desk can
 * be reached, so the code is taken with a party; the pick script then sends the whole party to the PC (CM_SoloStash) and
 * gives the chosen one at Lv5, as Character Mode's activation boxes the picker's starter.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed char s8;
typedef signed short s16;
typedef signed int s32;

#if !defined(VAR_SOLO) || !defined(SHIM_DISPATCH) || !defined(SHIM_CATCH_STUB) || !defined(NUM_SPECIES)
#error "compile with -DVAR_SOLO -DVAR_SOLO_HI -DVAR_SOLO_LO, the SOLO_* table addresses and the SHIM_* entry points"
#endif
#define STR_(x) #x
#define STR(x) STR_(x)
#define SHIM_CATCH_STUB_STR STR(SHIM_CATCH_STUB)
#define FLAG_CHARACTER_MODE 0x2B0
#define VAR_CM_STARTER      0x40E4
#define VAR_RESULT          0x800D
#define SOLO_MARK_PICK      0xFFFE      /* VAR_CM_STARTER: the confirm pre-entry runs the Solo form list */
#define SOLO_MARK_REFUSED   0xFFFD      /* VAR_CM_STARTER: "only before you have any Pokemon" */
#define MON_SIZE 100
#define MON_DATA_SPECIES 18
#define MON_DATA_IS_EGG  54
#define EOS 0xFF
#define X_BASE 2000

#define FlagGet       ((u8   (*)(u16))                 0x081148A1)
#define GetVarPointer ((u16 *(*)(u16))                 0x08114601)
#define GetMonData    ((u32  (*)(void *, int, void *)) 0x081C2FB9)
#define CopyMonToPC   ((u8   (*)(void *))              0x081C4131)
#define Alloc         ((void *(*)(u32, u32))           0x080033ED)
#define Free          ((void (*)(void *))              0x0800344D)
#define MultichoiceDynamic_PushElement ((void (*)(const u8 *, s32)) 0x0820B93D)
#define CB2_InitBattle ((void (*)(void))                0x0807F80D)
#define FreeResetData_ReturnToOvOrDoEvolutions ((void (*)(void)) 0x08087771)

#define CM_CheatDispatchHook    ((void (*)(void))   SHIM_DISPATCH)
#define CM_GiveMonToPlayerGated ((u8 (*)(void *))   SHIM_GIVE_GATE)
#define CM_GiveMonNativeGated   ((void (*)(void *)) SHIM_GIVE_NATIVE)
#define CATCH_GIVE_RET 0x080A7BDF      /* the battle catch's BL 0x080A7BDA returns here (lr survives the trampoline) */
#define sCodeBuffer        ((const u8 *)         0x0203CCE0)
#define gSpecialVar_Result (*(volatile u16 *)    0x0200560C)
#define gPlayerParty       ((u8 *)               0x0201B960)
#define gPlayerPartyCount  (*(volatile u8 *)     0x0201B95D)
#define gBattleTypeFlags   (*(volatile u32 *)    0x020002C0)
#define gBattleMainFunc    (*(void (* volatile *)(void)) 0x03002284)
#define gLeveledUpInBattle (*(volatile u8 *)     0x030022E0)

#define BATTLE_TYPE_DOUBLE         (1 << 0)
#define BATTLE_TYPE_TRAINER        (1 << 3)
#define BATTLE_TYPE_MULTI          (1 << 6)
#define BATTLE_TYPE_TWO_OPPONENTS  (1 << 15)
#define BATTLE_TYPE_INGAME_PARTNER (1 << 22)
/* link, Safari, Battle Tower, Wally, e-Reader, the Frontier facilities, recorded, Trainer Hill, secret base */
#define SOLO_SKIP_TYPES ((1 << 1) | (1 << 7) | (1 << 8) | (1 << 9) | (1 << 11) | (1 << 16) | (1 << 17) | (1 << 18) \
                         | (1 << 19) | (1 << 20) | (1 << 21) | (1 << 24) | (1 << 25) | (1 << 26) | (1 << 27))

#define SOLO_FAMILY  ((const u16 *) SOLO_FAMILY_ADDR)
#define SOLO_NUMS    ((const u16 *) SOLO_NUMS_ADDR)
#define SOLO_FIRST   ((const u16 *) SOLO_FIRST_ADDR)
#define SOLO_SPECIES ((const u16 *) SOLO_SPECIES_ADDR)
#define SOLO_LABEL(e) ((const u8 *) SOLO_LABELS_ADDR + (u32) (e) * 18)

static u16 VarGet(u16 v) { return *GetVarPointer(v); }
static void VarSet(u16 v, u16 x) { *GetVarPointer(v) = x; }

static void copy(u8 *d, const u8 *s, u32 n)
{
    u32 i;

    for (i = 0; i < n; i++)
        d[i] = s[i];
}

u16 CM_SoloSpecies(void)
{
    u16 s = VarGet(VAR_SOLO);

    if (s == 0 || s >= NUM_SPECIES || FlagGet(FLAG_CHARACTER_MODE))
        return 0;
    return s;
}

static int RealMon(const u8 *raw)        /* a slot holding a Pokemon (personality / OT id of an empty slot are 0) */
{
    return ((const u32 *) raw)[0] != 0 || ((const u32 *) raw)[1] != 0;
}

static int SoloFighter(u16 solo, u8 *raw, int needAlive)
{
    u32 sp;

    if (!RealMon(raw))
        return 0;
    sp = GetMonData(raw, MON_DATA_SPECIES, 0);
    if (sp == 0 || sp >= NUM_SPECIES || SOLO_FAMILY[sp] != SOLO_FAMILY[solo] || GetMonData(raw, MON_DATA_IS_EGG, 0))
        return 0;
    return !needAlive || *(const u16 *) (raw + 0x56) != 0;       /* struct Pokemon hp */
}

static int SoloAliveCount(u16 solo)
{
    int i, n = 0;

    for (i = 0; i < 6; i++)
        n += SoloFighter(solo, gPlayerParty + i * MON_SIZE, 1);
    return n;
}

static int PartyHasMon(void)
{
    int i;

    for (i = 0; i < 6; i++)
        if (RealMon(gPlayerParty + i * MON_SIZE) && GetMonData(gPlayerParty + i * MON_SIZE, MON_DATA_SPECIES, 0))
            return 1;
    return 0;
}

/* ------------------------------------------------------------------ the code
 * CM_SoloDispatch calls this when neither the hack nor Character Mode matched the typed code. SOLO<digits> (or
 * SOLOX<digits> for a hack-only species): a number Lazarus has -> VAR_CM_STARTER = SOLO_MARK_PICK and VAR_SOLO_HI = its
 * index; refused (Character Mode on, or Solo already chosen: one mode per save) -> SOLO_MARK_REFUSED. Returns 1 when it
 * handled the code (an unknown number returns 0: the hack's own "invalid code" answer follows). Case-folded like the
 * hack's codes. A party is allowed (ruling 5 note at the top). */
static u8 Fold(u8 c)
{
    return (c >= 0xD5 && c <= 0xEE) ? (u8) (c - 0xD5 + 0xBB) : c;    /* a-z -> A-Z */
}

int CM_SoloCode(const u8 *code)
{
    static const u8 solo[4] __attribute__((section(".text"))) = {0xCD, 0xC9, 0xC6, 0xC9};   /* S O L O */
    u32 i, k = 4, no = 0, digits = 0, x = 0;

    for (i = 0; i < 4; i++)
        if (Fold(code[i]) != solo[i])
            return 0;
    if (Fold(code[k]) == 0xD2) {                 /* X: a hack-only species' letter id */
        x = 1;
        k++;
    }
    for (; k < 11 && code[k] != EOS; k++) {
        if (code[k] < 0xA1 || code[k] > 0xAA)
            return 0;
        no = no * 10 + (code[k] - 0xA1);
        digits++;
    }
    if (digits == 0 || digits > 4)
        return 0;
    if (x)
        no += X_BASE;
    for (i = 0; i < SOLO_COUNT; i++)
        if (SOLO_NUMS[i] == no)
            break;
    if (i == SOLO_COUNT)
        return 0;
    if (FlagGet(FLAG_CHARACTER_MODE) || VarGet(VAR_SOLO) != 0) {
        VarSet(VAR_CM_STARTER, SOLO_MARK_REFUSED);
        return 1;
    }
    VarSet(VAR_SOLO_HI, (u16) i);
    VarSet(VAR_CM_STARTER, SOLO_MARK_PICK);
    return 1;
}

/* callnative before the form list: one row per entry of the chosen number (heap names: the engine frees them),
 * item id = the entry's 1-based place in the number's list (never a species: B returns MULTI_B_PRESSED 127, which is
 * Pinsir's species id). VAR_RESULT = the number of rows. */
void CM_SoloPushForms(void)
{
    u16 idx = VarGet(VAR_SOLO_HI), e;
    u16 *result = GetVarPointer(VAR_RESULT);

    *result = 0;
    if (idx >= SOLO_COUNT)
        return;
    for (e = SOLO_FIRST[idx]; e < SOLO_FIRST[idx + 1]; e++) {
        u8 *buf = Alloc(18, 0);
        if (buf == 0)
            break;
        copy(buf, SOLO_LABEL(e), 18);
        MultichoiceDynamic_PushElement(buf, (s32) (e - SOLO_FIRST[idx] + 1));
        (*result)++;
    }
}

/* callnative after the list: VAR_RESULT = the chosen row's item id (1..rows; B: 127). A row -> VAR_SOLO = its species,
 * VAR_RESULT = 1 (the script gives it at Lv5); else VAR_RESULT = 0. */
void CM_SoloCommit(void)
{
    u16 idx = VarGet(VAR_SOLO_HI), pick = VarGet(VAR_RESULT);

    VarSet(VAR_SOLO_HI, 0);
    VarSet(VAR_RESULT, 0);
    if (idx >= SOLO_COUNT || pick == 0 || pick > SOLO_FIRST[idx + 1] - SOLO_FIRST[idx])
        return;
    VarSet(VAR_SOLO, SOLO_SPECIES[SOLO_FIRST[idx] + pick - 1]);
    VarSet(VAR_RESULT, 1);
}

/* callnative after CM_SoloCommit, before the give (ruling 5): every Pokemon in the party goes to the PC (the starter the
 * game gave before the desk), so the chosen one is given into an empty party. A Pokemon the full PC cannot take stays. */
void CM_SoloStash(void)
{
    int i, k;

    for (i = 0; i < 6; i++) {
        u8 *m = gPlayerParty + i * MON_SIZE;
        if (RealMon(m) && GetMonData(m, MON_DATA_SPECIES, 0) && CopyMonToPC(m) == 1) {
            for (k = 0; k < MON_SIZE; k++)
                m[k] = 0;
        }
    }
    for (i = 0, k = 0; i < 6; i++)               /* keep the party contiguous (a gap drops a slot on recount) */
        if (RealMon(gPlayerParty + i * MON_SIZE)) {
            if (k != i) {
                copy(gPlayerParty + k * MON_SIZE, gPlayerParty + i * MON_SIZE, MON_SIZE);
                for (int j = 0; j < MON_SIZE; j++)
                    gPlayerParty[i * MON_SIZE + j] = 0;
            }
            k++;
        }
    gPlayerPartyCount = (u8) k;
}

/* gSpecials[0x222]: the desk's code matcher. Character Mode's (which runs the hack's own first) decides; when neither
 * matched (no native code: gSpecialVar_Result 0; no CM code: VAR_CM_STARTER 0) a SOLO<n> code is tried. */
void CM_SoloDispatch(void)
{
    CM_CheatDispatchHook();
    if (gSpecialVar_Result == 0 && VarGet(VAR_CM_STARTER) == 0)
        CM_SoloCode(sCodeBuffer);
}

/* The catch / gift trampoline (GiveMonToPlayer's gated callers): in Solo a gift goes to the PC once the party has a
 * Pokemon (ruling 9); the battle catch (its call returns to CATCH_GIVE_RET) joins the battle's family party, which
 * CM_SoloFinishBattle merges back. Anything else: Character Mode's gate, unchanged. */
__attribute__((noinline)) u8 CM_SoloGiveGate(void *mon)
{
    if (CM_SoloSpecies() && PartyHasMon() && __builtin_return_address(0) != (void *) CATCH_GIVE_RET)
        return CopyMonToPC(mon);
    return CM_GiveMonToPlayerGated(mon);
}

/* The 112 native gives (callnative 0x0820DF41 in the hack's scripts, CM's gate first): in Solo every scripted gift but
 * the first Pokemon goes to the PC (ruling 9). gSpecialVar_Result = 1 tells the give's tail "sent to the PC", as the
 * shim's own gate does. */
void CM_SoloGiveNative(void *ctx)
{
    u8 before = gPlayerPartyCount, after;

    CM_GiveMonNativeGated(ctx);
    if (!CM_SoloSpecies())
        return;
    after = gPlayerPartyCount;
    if (after > before && after >= 2) {
        u8 *m = gPlayerParty + (after - 1) * MON_SIZE;
        if (CopyMonToPC(m) == 1) {
            int j;
            for (j = 0; j < MON_SIZE; j++)
                m[j] = 0;
            gPlayerPartyCount = after - 1;
            gSpecialVar_Result = 1;
        }
    }
}

/* Solo gifts (user ruling 2026-12-08): the Daycare egg and an in-game trade's received Pokemon go to the PC too. A party
 * left with one Pokemon keeps it. BoxSlot: the slot to the PC, the party closed up. */
#define GiveEggFromDaycare ((void (*)(void)) 0x080FC489)     /* gSpecials[0xBB] (EggHatch 0xC5 - 10); a thunk to
                                                              * _GiveEggFromDaycare(sb1 + 0x30AC), which writes the egg
                                                              * into the last slot and compacts the party */
#define gSpecialVar_0x8005 (*(volatile u16 *) 0x020055FE)
static void __attribute__((unused)) BoxSlot(int slot)
{
    u8 n = gPlayerPartyCount;
    u8 *m = gPlayerParty + slot * MON_SIZE;
    int i;

    if (slot < 0 || slot >= 6 || slot >= n || n < 2 || !RealMon(m) || CopyMonToPC(m) != 1)
        return;
    for (i = slot * MON_SIZE; i < (n - 1) * MON_SIZE; i++)
        gPlayerParty[i] = gPlayerParty[i + MON_SIZE];
    for (i = (n - 1) * MON_SIZE; i < n * MON_SIZE; i++)
        gPlayerParty[i] = 0;
    gPlayerPartyCount = n - 1;
}

/* gSpecials[0xBB] -> here: the hack's GiveEggFromDaycare, then the new egg (the last slot) to the PC in Solo. */
void CM_SoloGiveEgg(void)
{
    u8 before = gPlayerPartyCount;

    GiveEggFromDaycare();
    (void) before;                                /* unused in the CM_SOLO_OLD_GIFTS control */
#ifndef CM_SOLO_OLD_GIFTS
    if (CM_SoloSpecies() && gPlayerPartyCount > before)
        BoxSlot(gPlayerPartyCount - 1);
#endif
}

/* The 4 in-game trade wrappers' `goto <resume>` words -> a Solo stub `callnative CM_SoloTradeToPC; goto <resume>`: the
 * scene has run (waitstate), the received Pokemon sits in the traded slot gSpecialVar_0x8005 (the wrapper's copyvar). */
void CM_SoloTradeToPC(void)
{
#ifndef CM_SOLO_OLD_GIFTS
    if (CM_SoloSpecies())
        BoxSlot(gSpecialVar_0x8005);
#endif
}

/* The catch-odds veneer (Cmd_handleballthrow's `cmp r6,#254; bhi` became a BL here): in Solo every throw is a sure
 * catch (ruling 6): take the original bhi's target (return + 12, as the shim's stub does). Otherwise go on to the shim's
 * CM_CatchOddsStub with lr as the BL left it. r6 = the odds; r0-r3 are dead at the site (the shim's stub calls C). */
__attribute__((naked)) void CM_SoloCatchOddsStub(void)
{
    __asm__ volatile(
        "push {lr}\n\t"
        "bl CM_SoloSpecies\n\t"
        "pop {r1}\n\t"
        "cmp r0, #0\n\t"
        "bne 1f\n\t"
        "mov lr, r1\n\t"
        "ldr r1, 2f\n\t"
        "bx r1\n\t"
        "1:\n\t"
        "mov r6, #255\n\t"
        "add r1, #12\n\t"
        "bx r1\n\t"
        ".align 2\n"
        "2: .word " SHIM_CATCH_STUB_STR "\n\t");
}

/* ------------------------------------------------------------------ battles */
struct SoloCopy { u8 party[600]; u8 map[6]; u8 n; u8 pad; };

static struct SoloCopy *CopyGet(void)
{
    return (struct SoloCopy *) (((u32) VarGet(VAR_SOLO_HI) << 16) | VarGet(VAR_SOLO_LO));
}

static void CopySet(void *p)
{
    VarSet(VAR_SOLO_HI, (u16) ((u32) p >> 16));
    VarSet(VAR_SOLO_LO, (u16) ((u32) p & 0xFFFF));
}

void CM_CB2_InitBattle(void)
{
    struct SoloCopy *b;
    u16 solo;
    int i, k, lim;

    CB2_InitBattle();
    solo = CM_SoloSpecies();
    if (!solo)
        return;
    CopySet(0);                                   /* never a stale pointer */
    if ((gBattleTypeFlags & SOLO_SKIP_TYPES) || SoloAliveCount(solo) == 0)
        return;
    /* Two trainers who spotted the player together (decided on the whole party): 1-vs-2 (user ruling 2026-12-08, every
     * GBA hack): with one family member the battle still gets the family copy, one Pokemon against both trainers; the
     * engine's SetBattlePartyIds gives player battler 2 the copy's empty slot 1 (absent). CM_SOLO_OLD_TWO = the old rule
     * (the whole party), the negative control. */
#ifdef CM_SOLO_OLD_TWO
    if ((gBattleTypeFlags & BATTLE_TYPE_TWO_OPPONENTS) && !(gBattleTypeFlags & BATTLE_TYPE_INGAME_PARTNER)
        && SoloAliveCount(solo) < 2)
        return;
#endif
    b = Alloc(sizeof(struct SoloCopy), 0);
    if (b == 0)
        return;
    copy(b->party, gPlayerParty, 600);
    lim = (gBattleTypeFlags & BATTLE_TYPE_INGAME_PARTNER) ? 3 : 6;
    for (i = 0, k = 0; i < 6; i++)
        if (k < lim && SoloFighter(solo, b->party + i * MON_SIZE, 0)) {
            copy(gPlayerParty + k * MON_SIZE, b->party + i * MON_SIZE, MON_SIZE);
            b->map[k++] = (u8) i;
        }
    b->n = (u8) k;
    for (i = k * MON_SIZE; i < 600; i++)
        gPlayerParty[i] = 0;
    gPlayerPartyCount = (u8) k;
    CopySet(b);
    /* Ruling 8: a one-trainer double with fewer than two family members alive is fought as a single against the same
     * team (CB2_InitBattleInternal ORed the trainer's double flag in; nothing has read it yet). */
    if ((gBattleTypeFlags & BATTLE_TYPE_DOUBLE) && !(gBattleTypeFlags & (BATTLE_TYPE_TWO_OPPONENTS | BATTLE_TYPE_MULTI))
        && SoloAliveCount(solo) < 2)
        gBattleTypeFlags &= ~BATTLE_TYPE_DOUBLE;
}

void CM_SoloFinishBattle(void)
{
    struct SoloCopy *b = CM_SoloSpecies() ? CopyGet() : 0;
    int k, j, n;
    u8 lv, nlv = 0;

    gBattleMainFunc = FreeResetData_ReturnToOvOrDoEvolutions;
    if (b) {
        lv = gLeveledUpInBattle;
        for (k = 0; k < b->n; k++) {
            copy(b->party + b->map[k] * MON_SIZE, gPlayerParty + k * MON_SIZE, MON_SIZE);
#ifndef CM_SOLO_OLD_EVO
            if (lv & (1 << k))
                nlv |= (u8) (1 << b->map[k]);
#else
            nlv = lv;                             /* negative control: battle-slot bits on the real party */
#endif
        }
        if (!(gBattleTypeFlags & BATTLE_TYPE_TRAINER))
            for (k = b->n; k < 6; k++) {          /* a wild catch joined the battle party */
                u8 *src = gPlayerParty + k * MON_SIZE;
                if (!RealMon(src) || !GetMonData(src, MON_DATA_SPECIES, 0))
                    continue;
                for (j = 0; j < 6 && RealMon(b->party + j * MON_SIZE); j++)
                    ;
                if (j < 6)
                    copy(b->party + j * MON_SIZE, src, MON_SIZE);
                else
                    CopyMonToPC(src);
            }
        copy(gPlayerParty, b->party, 600);
        for (n = 0; n < 6 && RealMon(gPlayerParty + n * MON_SIZE); n++)
            ;
        gPlayerPartyCount = (u8) n;
        gLeveledUpInBattle = nlv;
        Free(b);
        CopySet(0);
    }
    FreeResetData_ReturnToOvOrDoEvolutions();
}

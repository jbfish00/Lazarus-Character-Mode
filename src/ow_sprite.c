/*
 * ow_sprite.c — the player's walk/run sprite follows the character
 * (2026-10-21, ../game_plans/overworld_sprites.md; Seaglass's design).
 *
 * Linked on its own at OW_CODE_ADDR (tools/character_mode/lazarus_ow_player.py
 * has the measurements). Entry points:
 *
 *   CM_GetObjectEventGraphicsInfo  GetObjectEventGraphicsInfo (0x081183B8)
 *       jumps here from an 8-byte entry trampoline. For one of the player's
 *       ids (OW_IDS: every outfit x gender x state, see the builder) with
 *       Character Mode on and a sprite for the character, it returns that
 *       character's graphics info for that state. Everything else goes to
 *       CM_OrigGetObjectEventGraphicsInfo, which replays the 8 overwritten bytes
 *       and resumes the original at +8. Since 2026-12-25 the ride, surf,
 *       underwater, field move, fishing, watering and decorating ids are in the
 *       list too; before, those states stayed stock.
 *   CM_RefreshPlayerAvatar  ObjectEventSetGraphicsId(player, its current id),
 *       the game's own sprite swap, so the new look shows at once.
 *   CM_SweepThenRefresh  the activation script's callnative: the party sweep it
 *       always ran (CM_SweepPartyToPCNative, SWEEP_PARTY), then the refresh. One
 *       callnative, the same 5 bytes, so the confirm script keeps its length.
 *       The debug off code (CMDBGOFF) doesn't refresh: the stock look returns at
 *       the next map load.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;

#if !defined(OW_INFO_TABLE) || !defined(NUM_CHARACTERS) || !defined(GET_INFO_RESUME) \
    || !defined(SWEEP_PARTY) || !defined(OW_IDS)
#error "the injector passes OW_INFO_TABLE, OW_IDS, NUM_CHARACTERS, GET_INFO_RESUME and SWEEP_PARTY"
#endif

#define FLAG_CHARACTER_MODE 0x2B0
#define VAR_CM_CHAR         0x40E0

#define FlagGet       ((u8 (*)(u16)) 0x081148A1)
#define GetVarPointer ((u16 *(*)(u16)) 0x08114601)
#define ObjectEventSetGraphicsId ((void (*)(u8 *, u16)) 0x08117C71)
#define OBJECT_EVENTS ((u8 *) 0x0200566C)                           /* gObjectEvents, stride 0x24 */
#define OBJECT_EVENT_SIZE 0x24
#define OBJECT_EVENT_COUNT 16
#define OBJECT_EVENT_GFX_ID 4                                       /* u16 graphicsId */
#define OBJ_ACTIVE    (1u << 0)
#define OBJ_IS_PLAYER (1u << 16)                                    /* in the u32 flags word at +0 */

/* The player's graphics ids, by state (2026-12-25): OW_IDS = {u16 graphics id, u16 state} pairs, 0xFFFF ends it; state 0 =
 * on foot, then the builder's STATES order (bike / ride, surf, underwater, field move, fishing, watering, ...).
 * OW_INFO_TABLE[state][character - 1] = that character's graphics info, 0 = the stock player's. */
#define OW_INFOS ((const void *const *) OW_INFO_TABLE)
#define IDS      ((const u16 *) OW_IDS)

const void *CM_OrigGetObjectEventGraphicsInfo(u16 graphicsId);

/* A new game over an old save: the "Your name?" screen of the professor's speech comes before the save block is
 * cleared, so the flag still names the old character there. gMain.callback2 is then one of the naming screen's own
 * two callbacks and the screen returns into main_menu.o. Any other naming screen returns elsewhere. (2026-12-26) */
#define MAIN_CALLBACK2       (*(const u32 *) 0x030014BC)            /* SetMainCallback2 (0x08000684) */
#define CB2_LoadNamingScreen 0x08186C45u
#define CB2_NamingScreen     0x081890D9u
#define NAMING_SCREEN        (*(const u8 *const *) 0x0201ADF0)      /* sNamingScreen, set by DoNamingScreen (0x08186BC8) */
#define NAMING_RETURN        0x1E3C                                 /* its returnCallback */
#define MAIN_MENU_LO         0x08170064u
#define MAIN_MENU_HI         0x08172C60u

static u32 NewGameName(void)
{
    u32 cb = MAIN_CALLBACK2;

    if ((cb != CB2_LoadNamingScreen && cb != CB2_NamingScreen) || NAMING_SCREEN == 0)
        return 0;
    cb = *(const u32 *) (NAMING_SCREEN + NAMING_RETURN);
    return cb >= MAIN_MENU_LO && cb < MAIN_MENU_HI;
}

const void *CM_GetObjectEventGraphicsInfo(u16 graphicsId)
{
    const u16 *p;

    for (p = IDS; p[0] != 0xFFFF; p += 2)
    {
        if (p[0] != graphicsId)
            continue;
        if (FlagGet(FLAG_CHARACTER_MODE) && !NewGameName())
        {
            u16 id = *GetVarPointer(VAR_CM_CHAR);
            const void *info;
            if (id != 0 && id <= NUM_CHARACTERS && (info = OW_INFOS[p[1] * NUM_CHARACTERS + id - 1]) != 0)
                return info;
        }
        break;
    }
    return CM_OrigGetObjectEventGraphicsInfo(graphicsId);
}

/* The player's object is found by its isPlayer bit (Lazarus has Pokemon
 * followers too, as Seaglass does). */
void CM_RefreshPlayerAvatar(void)
{
    u32 i;

    for (i = 0; i < OBJECT_EVENT_COUNT; i++)
    {
        u8 *obj = OBJECT_EVENTS + i * OBJECT_EVENT_SIZE;
        u32 flags = *(u32 *) obj;
        if ((flags & (OBJ_ACTIVE | OBJ_IS_PLAYER)) == (OBJ_ACTIVE | OBJ_IS_PLAYER))
        {
            ObjectEventSetGraphicsId(obj, *(u16 *) (obj + OBJECT_EVENT_GFX_ID));
            return;
        }
    }
}

void CM_SweepThenRefresh(void)
{
    ((void (*)(void)) SWEEP_PARTY)();
    CM_RefreshPlayerAvatar();
}

/* The original's first 8 bytes, replayed (r2 = its literal 0xFE1C0000), then a
 * jump to the rest of it. r1 is free there: the original sets it before every
 * read. Its own `pop {r1}; bx r1` returns to our caller. */
#define STR_(x) #x
#define STR(x) STR_(x)
__asm__(
    "    .syntax unified\n"
    "    .text\n"
    "    .align 2\n"
    "    .global CM_OrigGetObjectEventGraphicsInfo\n"
    "    .thumb_func\n"
    "CM_OrigGetObjectEventGraphicsInfo:\n"
    "    ldr r2, 1f\n"
    "    mov ip, r2\n"
    "    lsls r3, r0, #16\n"
    "    lsrs r0, r3, #16\n"
    "    ldr r1, 2f\n"
    "    bx r1\n"
    "    .align 2\n"
    "1:  .word 0xFE1C0000\n"
    "2:  .word " STR(GET_INFO_RESUME) "\n"
    "    .syntax divided\n");

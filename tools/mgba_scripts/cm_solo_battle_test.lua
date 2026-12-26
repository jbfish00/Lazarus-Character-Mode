-- Live layer: Solo Mode's battle lock (2026-12-05; src/solo_mode.c CM_CB2_InitBattle / CM_SoloFinishBattle).
-- From del_end.ss (free roam, 6,33 town; party [Popplio 728]) a Pikachu (species 25, its 100 raw bytes taken from
-- town015.ss, where it sits in slot 1: the struct is self-contained, encrypted by its own pid / ot id) is written into
-- slot 1, so the party is [Popplio, Pikachu]: two families. Character Mode is off. VAR_SOLO = SOLO (25 = Pikachu's
-- family, 0 = Solo off). The player walks wild_hunt.lua's route into grass until a wild battle starts, then runs.
--   SOLO=25: at the intro the battle party is [Pikachu] alone (count 1), the copy pointer is set, Pikachu is the mon sent
--            out; after the battle the party is [Popplio, Pikachu] again (same order) and the copy pointer is cleared.
--   SOLO=0:  control: the battle party is the whole party (count 2) and Popplio (slot 0) is sent out.
--   TWO=1:   1-vs-2 (2026-12-10; ruling 2026-12-08): BATTLE_TYPE_TWO_OPPONENTS is ORed into gBattleTypeFlags right
--            after CM_CB2_InitBattle's call of the engine's CB2_InitBattle (its first BL; the wrapper is read off the
--            hooked literal 0x080811B8) and cleared again at the end of that frame, so only Solo's decision sees two
--            trainers. With one family member the copy is still made (the SOLO=25 assertions); the CM_SOLO_OLD_TWO
--            build keeps the whole party there and FAILS them.
--   WHITE=1: blackout (2026-12-20; as Seaglass's layer): at the action menu the battler's HP is set to 1 (once) and the
--            foe made fast, strong and bulky; FIGHT until the foe's hit lands. SOLO=25: Pikachu faints with Popplio alive
--            -> a lost battle (gBattleOutcome 2, 800 frames after the faint), Popplio never sent out, afterwards
--            [Popplio, Pikachu] with Pikachu healed by the whiteout. SOLO=0: Popplio leads and faints; the battle goes on.
--   EVO=1:   evolution (2026-12-20; as Seaglass's layer): slot 1 is re-encoded as Caterpie (10) Lv6, 1 EXP short of Lv7
--            (Medium Fast 343), one move (Tackle); the foe is set to 1 HP and FIGHT wins. SOLO=10: the battle party is
--            [Caterpie] alone, Caterpie (battle slot 0, real slot 1) levels, and after the battle the real slot 1 evolves
--            into Metapod (11) while Popplio (slot 0) is untouched: CM_SoloFinishBattle remaps gLeveledUpInBattle from
--            battle slots to real slots. The CM_SOLO_OLD_EVO build checks Popplio instead and FAILS. SOLO=0: Popplio
--            leads and wins; the native path: slot 1 is Metapod exactly when its level reached 7 (party Exp. Share).
-- Env: SOLO, TWO, WHITE, EVO, CM_EXPECT_CHECKS, CM_SHOT (png prefix).
local H = dofile("tools/mgba_scripts/harness.lua")
local FLAG_CM, VAR_SOLO, VAR_HI, VAR_LO = 0x2B0, 0x40E2, 0x40E3, 0x40E5
local SOLO = tonumber(os.getenv("SOLO") or "25")
local SHOT = os.getenv("CM_SHOT")
local D = dofile("tools/mgba_scripts/mon_decrypt.lua")
local EXPAND = 0x08088928
local INTROS = {[0x08575304] = true, [0x08575318] = true}
local GBATTLEMONS = 0x02000360
local PIKACHU = "88f27b1b6b49c93cbbd5d5d5d5d5d5d5d5d50202bbd5d5d5d5d5d500959b0000fabbb2279ebb5238e3897318c4bbe627cebb"
    .. "b227fda59a27e3bbb227e3bbb227e3bbb227e3e1372627e9951be3bbb2270000000005ff120012000b000a000e0009000c00"
local K = H.KEY
local introAt, inBattle, after, done = nil, nil, nil, false
local WHITE = os.getenv("WHITE") == "1"
local EVO = os.getenv("EVO") == "1"
local wonAt, evoSet = nil, false
local firstEnd = nil
local OUTCOME = 0x020006A0                 -- gBattleOutcome (intake/data/lazarus.symmatch.json; WHITE asserts it both ways)
local weakened, faintAt, outcomeAfter, xSent, endedAt = false, nil, nil, false, nil
local function cptr() return (H.varGet(VAR_HI) << 16) | H.varGet(VAR_LO) end
local FLAGS, TWO_OPP, twoSet, twoCleared = 0x020002C0, 1 << 15, nil, false
if os.getenv("TWO") == "1" then
    local fn = emu:read32(0x080811B8) & ~1
    local at
    for a = fn, fn + 0x20, 2 do
        if (emu:read16(a) >> 11) == 0x1E and (emu:read16(a + 2) >> 11) == 0x1F then at = a + 4 break end
    end
    assert(at, "no BL in CM_CB2_InitBattle")
    H.log(string.format("TWO: CM_CB2_InitBattle %08X, flags set at %08X", fn, at))
    emu:setBreakpoint(function()
        if twoSet then return end
        twoSet = H.frame()
        emu:write32(FLAGS, emu:read32(FLAGS) | TWO_OPP)
    end, at)
    H.onFrame(function(f)
        if twoSet and not twoCleared and f >= twoSet then
            twoCleared = true
            emu:write32(FLAGS, emu:read32(FLAGS) & ~TWO_OPP)
            H.log(string.format("TWO: flag cleared, party count now %d", emu:read8(H.gPlayerPartyCount)))
        end
    end)
end

local function party()
    local t = {}
    for i = 0, 5 do t[#t + 1] = D.decode(H.gPlayerParty + i * 100).species end
    return t
end

emu:setBreakpoint(function()
    if introAt then return end
    if INTROS[emu:readRegister("r0")] then
        introAt = H.frame()
        H.clearInput()                       -- the walking route's remaining presses
        local p = party()
        inBattle = {count = emu:read8(H.gPlayerPartyCount), s0 = p[1], s1 = p[2],
                    ptr = (H.varGet(VAR_HI) << 16) | H.varGet(VAR_LO)}
        H.log(string.format("intro: battle party count=%d [%d,%d] copy=%08X", inBattle.count, p[1], p[2], inBattle.ptr))
    end
end, EXPAND)

H.onFrame(function(f)
    if f == 5 then
        assert(#PIKACHU == 200, "Pikachu fixture is " .. #PIKACHU .. " hex chars")
        for i = 0, 99 do emu:write8(H.gPlayerParty + 100 + i, tonumber(PIKACHU:sub(2 * i + 1, 2 * i + 2), 16)) end
        emu:write8(H.gPlayerPartyCount, 2)
        if EVO then   -- Caterpie Lv6, 342 EXP (Lv7 = 343), Tackle only (a full move list would prompt on Metapod's Harden)
            D.edit(H.gPlayerParty + 100, function(g, a) g.species = 10; g.item = 0; g.exp = 342; a.moves = {33, 0, 0, 0}; a.pp = {35, 0, 0, 0} end)
            emu:write8(H.gPlayerParty + 100 + 0x54, 6)
            local m = D.decode(H.gPlayerParty + 100)
            H.log(string.format("EVO: slot 1 species %d exp %d checksum ok %s", m.species, m.exp, tostring(m.ok)))
        end
        local a = H.flagAddr(FLAG_CM); emu:write8(a, emu:read8(a) & (0xFF ~ (1 << (FLAG_CM % 8))))
        H.varSet(VAR_SOLO, SOLO); H.varSet(VAR_HI, 0); H.varSet(VAR_LO, 0)
        local p = party()
        H.log(string.format("setup: solo=%d party count=%d [%d,%d]", SOLO, emu:read8(H.gPlayerPartyCount), p[1], p[2]))
        local seq = {}
        local function add(k, n) for _ = 1, n do seq[#seq + 1] = k end end
        add(K.DOWN, 3); add(K.LEFT, 4); add(K.DOWN, 2); add(K.LEFT, 6); add(K.DOWN, 3)
        for _ = 1, 40 do add(K.DOWN, 2); add(K.UP, 2); add(K.LEFT, 1); add(K.DOWN, 2); add(K.UP, 2); add(K.RIGHT, 1) end
        for _, k in ipairs(seq) do H.press(k, 16, 8) end
    end
    if introAt and f == introAt + 400 then
        inBattle.sent = emu:read16(GBATTLEMONS)
        H.log("sent out: species " .. inBattle.sent)
        if SHOT then emu:screenshot(SHOT .. "_battle.png") end
    end
    if introAt and SHOT and f == introAt + 560 then emu:screenshot(SHOT .. "_menu.png") end
    if EVO and introAt and inBattle and f >= introAt + 420 and not wonAt then
        if not evoSet then evoSet = true; H.log("EVO: battler 0 species " .. emu:read16(GBATTLEMONS)) end
        if emu:read16(GBATTLEMONS + 0x60 + 0x2A) > 1 then emu:write16(GBATTLEMONS + 0x60 + 0x2A, 1) end   -- foe 1 HP (never revived)
        emu:write16(GBATTLEMONS + 0x06, 999)                                                              -- ours first
        if emu:read8(OUTCOME) == 1 then wonAt = f; H.log("EVO: won at f=" .. f) end
        if SHOT and (f - introAt) % 200 == 0 then
            emu:screenshot(SHOT .. "_e" .. (f - introAt) .. ".png")
            H.log(string.format("EVO f+%d: hp ours %d foe %d outcome %d", f - introAt, emu:read16(GBATTLEMONS + 0x2A), emu:read16(GBATTLEMONS + 0x60 + 0x2A), emu:read8(OUTCOME)))
        end
        -- the action and move cursors are remembered across battles: steer to FIGHT / move 1 (top-left) before each A
        local k = (f - introAt) % 140
        if k == 0 or k == 54 then H.press(K.LEFT, 4) elseif k == 12 or k == 66 then H.press(K.UP, 4)
        elseif k == 24 or k == 78 then H.press(K.A, 4) elseif k == 110 then H.press(K.B, 4) end
    end
    -- after the win only A (B would cancel the evolution scene)
    if EVO and wonAt and not done and f > wonAt and (f - wonAt) % 60 == 30 then H.press(K.A, 4) end
    if EVO and not done and ((wonAt and f == wonAt + 3000) or f == 16000) then
        done = true
        local p = party()
        local lv1 = emu:read8(H.gPlayerParty + 100 + 0x54)
        after = {count = emu:read8(H.gPlayerPartyCount), s0 = p[1], s1 = p[2], ptr = cptr()}
        H.log(string.format("EVO after: party count=%d [%d,%d] slot 1 Lv%d copy=%08X", after.count, p[1], p[2], lv1, after.ptr))
        if SHOT then emu:screenshot(SHOT .. "_after.png") end
        H.assertTrue("EVO: a wild battle started (intro seen)", introAt ~= nil and inBattle ~= nil)
        if not introAt or not inBattle then H.finish() return end
        H.assertTrue("EVO: the battle was won", wonAt ~= nil)
        if SOLO ~= 0 then
            H.assertEq("EVO: battle party = the family only (count)", inBattle.count, 1)
            H.assertEq("EVO: the mon sent out is Caterpie", inBattle.sent, 10)
            H.assertTrue("EVO: Caterpie reached Lv7", lv1 >= 7)
            H.assertEq("EVO: real slot 1 evolved into Metapod", after.s1, 11)
            H.assertTrue("EVO: Popplio (slot 0) untouched, party count 2", after.count == 2 and after.s0 == 728)
            H.assertEq("EVO: the copy pointer is cleared", after.ptr, 0)
        else
            H.assertEq("EVO off: Popplio (slot 0) is sent out", inBattle.sent, 728)
            H.assertEq("EVO off: slot 1 is Metapod exactly when it reached Lv7", after.s1, lv1 >= 7 and 11 or 10)
        end
        H.finish() return
    end
    if EVO then return end
    if WHITE and introAt and f >= introAt + 420 then
        if not weakened then
            weakened = true
            emu:write16(GBATTLEMONS + 0x2A, 1); emu:write16(GBATTLEMONS + 0x02, 1); emu:write16(GBATTLEMONS + 0x08, 1)   -- ours: 1 HP, attack + sp. atk 1
            H.log("WHITE: battler 0 (species " .. emu:read16(GBATTLEMONS) .. ") at 1 HP")
        end
        if not faintAt then
            emu:write16(GBATTLEMONS + 0x60 + 0x2A, 500); emu:write16(GBATTLEMONS + 0x60 + 0x06, 999)
            emu:write16(GBATTLEMONS + 0x60 + 0x02, 999); emu:write16(GBATTLEMONS + 0x60 + 0x08, 999)   -- foe: bulky, first, strong
        if SHOT and (f - introAt) % 300 == 0 then emu:screenshot(SHOT .. "_w" .. (f - introAt) .. ".png") end
            if emu:read16(GBATTLEMONS + 0x2A) == 0 then faintAt = f; H.log("WHITE: battler 0 fainted at f=" .. f) end
        end
        if SOLO ~= 0 and emu:read16(GBATTLEMONS) == 728 then xSent = true end
        if faintAt and f == faintAt + 800 then outcomeAfter = emu:read8(OUTCOME); H.log("WHITE: gBattleOutcome 800 frames after the faint: " .. outcomeAfter) end
        if not endedAt and faintAt and SOLO ~= 0 and inBattle.ptr ~= 0 and cptr() == 0 then endedAt = f; H.log("WHITE: battle ended at f=" .. f) end
        if not endedAt and faintAt and SOLO == 0 and f == faintAt + 900 then endedAt = f end
        if faintAt and SOLO ~= 0 and not endedAt and (f - faintAt) % 60 == 0 then H.press(K.B, 4) end
        if endedAt and SOLO ~= 0 and f < endedAt + 1500 and (f - endedAt) % 60 == 0 then H.press(K.A, 4) end
    end
    if WHITE and introAt and f > introAt + 420 and not faintAt and f < introAt + 6000 then
        local k = (f - introAt) % 120
        if k == 0 then H.press(K.A, 4) elseif k == 40 then H.press(K.A, 4) elseif k == 80 then H.press(K.B, 4) end
    end
    if WHITE and not done and ((endedAt and f == endedAt + (SOLO ~= 0 and 1600 or 1)) or f == 16000) then
        done = true
        local p = party()
        after = {count = emu:read8(H.gPlayerPartyCount), s0 = p[1], s1 = p[2], ptr = cptr()}
        H.log(string.format("after: party count=%d [%d,%d] copy=%08X", after.count, p[1], p[2], after.ptr))
        if SHOT then emu:screenshot(SHOT .. "_after.png") end
        H.assertTrue("a wild battle started (intro seen)", introAt ~= nil)
        if not introAt then H.finish() return end
        H.assertTrue("WHITE: battler 0 fainted", faintAt ~= nil)
        H.assertEq("WHITE: gBattleOutcome 800 frames after the faint", outcomeAfter or -1, SOLO ~= 0 and 2 or 0)
        if SOLO ~= 0 then
            H.assertEq("WHITE: battle party = the family only (count)", inBattle.count, 1)
            H.assertEq("WHITE: the mon sent out is Pikachu", inBattle.sent, 25)
            H.assertEq("WHITE: Popplio (not family) never sent out", xSent and 1 or 0, 0)
            H.assertTrue("WHITE: after, [Popplio, Pikachu] in their own slots", after.count == 2 and after.s0 == 728 and after.s1 == 25)
            local hp, mx = emu:read16(H.gPlayerParty + 100 + 0x56), emu:read16(H.gPlayerParty + 100 + 0x58)
            H.log("WHITE: Pikachu hp " .. hp .. "/" .. mx)
            H.assertTrue("WHITE: the whiteout healed Pikachu (HP = max)", hp == mx and hp > 0)
            H.assertEq("WHITE: the copy pointer is cleared", after.ptr, 0)
        end
        H.finish()
    end
    -- run: the action menu's Run is bottom-right; B clears text, the cycle repeats until the battle is over
    if not WHITE and introAt and f > introAt + 420 and f < introAt + 3000 and not after then
        local k = (f - introAt) % 120
        if k == 0 then H.press(K.RIGHT, 4) elseif k == 20 then H.press(K.DOWN, 4)
        elseif k == 40 then H.press(K.A, 4) elseif k == 80 then H.press(K.B, 4) end
    end
    if done or WHITE then return end
    -- Read the party 60 frames after the FIRST battle's copy is dropped: the run presses keep walking the player, and a second
    -- wild battle (a rightly one-mon party) could be on screen at a fixed time (2026-12-26). Never dropped = the timeout, a FAIL.
    if SOLO ~= 0 and not firstEnd and inBattle and inBattle.sent and inBattle.ptr ~= 0 and cptr() == 0 then
        firstEnd = f; H.log("first battle over at f=" .. f)
    end
    if (firstEnd and f == firstEnd + 60) or (introAt and not firstEnd and f == introAt + 3200) or f == 14000 then
        done = true
        local p = party()
        after = {count = emu:read8(H.gPlayerPartyCount), s0 = p[1], s1 = p[2], ptr = (H.varGet(VAR_HI) << 16) | H.varGet(VAR_LO)}
        H.log(string.format("after: party count=%d [%d,%d] copy=%08X", after.count, p[1], p[2], after.ptr))
        if SHOT then emu:screenshot(SHOT .. "_after.png") end
        H.assertTrue("a wild battle started (intro seen)", introAt ~= nil)
        if not introAt then H.finish() return end
        if SOLO ~= 0 then
            H.assertEq("battle party = the family only (count)", inBattle.count, 1)
            H.assertEq("battle party slot 0 is Pikachu", inBattle.s0, 25)
            H.assertTrue("the copy pointer is set during the battle", inBattle.ptr >= 0x02000000 and inBattle.ptr < 0x02040000)
            H.assertEq("the mon sent out is Pikachu", inBattle.sent, 25)
            H.assertEq("after: the whole party is back (count)", after.count, 2)
            H.assertTrue("after: same order [Popplio, Pikachu]", after.s0 == 728 and after.s1 == 25)
            H.assertEq("after: the copy pointer is cleared", after.ptr, 0)
        else
            H.assertEq("control: battle party = the whole party (count)", inBattle.count, 2)
            H.assertEq("control: Popplio (slot 0) is sent out", inBattle.sent, 728)
            H.assertTrue("control: after, [Popplio, Pikachu]", after.count == 2 and after.s0 == 728 and after.s1 == 25)
        end
        H.finish()
    end
end)

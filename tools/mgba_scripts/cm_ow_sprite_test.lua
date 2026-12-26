-- Live test: the player's overworld sprite follows the character (2026-10-22).
--
-- From naming.ss (the code-entry screen open at the Acrisia University desk),
-- type CM_CODE the way cm_cheat_ui_test.lua does, mash through the shipped
-- activation script, then read the player straight out of OBJ VRAM and palette
-- RAM against the expected art (tools/tests/ow_sprite_env.py writes it from the
-- SOURCE sheet, or for a native costume from the BASE ROM, never from the build).
--
--   CM_EXPECT=on   after the script: VRAM shows one of the character's frames
--                  and the palette is theirs; then walking in all four
--                  directions every sample is that direction's frame and each
--                  direction draws a step frame of its own.
--   CM_EXPECT=off  the code is refused: the player is not the character.
--
-- Env: CM_CODE (lowercase), CM_EXPECT, CM_OW_EXPECT, CM_OW_FRAME_BYTES,
--      CM_SHOTS (screenshot prefix), CM_OW_NATIVE_IMAGES (a native costume:
--      its images table is asserted instead of VRAM bytes).
local H = dofile("tools/mgba_scripts/harness.lua")
local K = H.KEY
local FLAG_CM, VAR_CHAR = 0x2B0, 0x40E0
local code = os.getenv("CM_CODE") or "misty"
local expectMode = os.getenv("CM_EXPECT") or "on"
local FB = tonumber(os.getenv("CM_OW_FRAME_BYTES") or "256")
local SHOTS = os.getenv("CM_SHOTS") or "/tmp/lz_ow"
local NATIVE_IMAGES = tonumber(os.getenv("CM_OW_NATIVE_IMAGES") or "")

local fh = assert(io.open(os.getenv("CM_OW_EXPECT"), "rb"))
local blob = fh:read("a"); fh:close()
local FRAMES, PAL = {}, {}
for i = 0, 17 do FRAMES[i] = blob:sub(i * FB + 1, (i + 1) * FB) end
for k = 0, 15 do PAL[k] = string.unpack("<I2", blob, 18 * FB + 2 * k + 1) end

-- pokeemerald's player layout: walk stands 0-2, walk steps 3-8 (south, north,
-- west; east is west flipped).
local WALK = { DOWN = { 0, 3, 4 }, UP = { 1, 5, 6 }, LEFT = { 2, 7, 8 }, RIGHT = { 2, 7, 8 } }
local RUN = { DOWN = { 9, 12, 13 }, UP = { 10, 14, 15 }, LEFT = { 11, 16, 17 }, RIGHT = { 11, 16, 17 } }

local G_OBJECT_EVENTS, OBJ_STRIDE = 0x0200566C, 0x24
local GSPRITES, SPRITE_SIZE = 0x0203B5CC, 0x44
-- The player's object by its active + isPlayer bits (flags word bits 0 and 16),
-- its sprite id at +0x23 (the same expansion layout Seaglass measured).
local playerSprite
function playerSprite()
    for i = 0, 15 do
        local o = G_OBJECT_EVENTS + i * OBJ_STRIDE
        if (emu:read32(o) & 0x10001) == 0x10001 then return GSPRITES + emu:read8(o + 0x23) * SPRITE_SIZE end
    end
    return nil
end
local function vramFrames()
    local b = playerSprite()
    if not b then return nil end
    local at = 0x06010000 + (emu:read16(b + 4) & 0x3FF) * 32
    local t = {}
    for k = 0, FB - 1, 4 do t[#t + 1] = string.pack("<I4", emu:read32(at + k)) end
    local cur, hit = table.concat(t), {}
    for i = 0, 17 do if FRAMES[i] == cur then hit[#hit + 1] = i end end
    return #hit > 0 and hit or nil
end
local function paletteOk()
    local b = playerSprite()
    if not b then return false end
    local pal = (emu:read16(b + 4) >> 12) & 15
    for k = 1, 15 do
        if emu:read16(0x05000200 + pal * 32 + 2 * k) ~= PAL[k] then return false end
    end
    return true
end
local function contains(t, v) for _, x in ipairs(t) do if x == v then return true end end return false end

local OBJECTS, SET_GFX, FLAG_GET = 0x0200566C, 0x08117C70, 0x081148A0
-- ---- every other player state (2026-12-25): bike / ride, surf, dive, field move, fishing, watering ----
-- CM_OW_STATES = "name:male id/female id:first frame:count,..." into CM_OW_ACT (the vendored <stem>_act.4bpp). The running
-- game's own ObjectEventSetGraphicsId(player, id) is called (a breakpoint on FlagGet turns one call into it), then video
-- memory and the palette are compared with the source art, standing and while the player moves.
local STATES, ACT, DIVE = {}, nil, {}
if os.getenv("CM_OW_STATES") then
    local ah = assert(io.open(os.getenv("CM_OW_ACT"), "rb")); ACT = ah:read("a"); ah:close()
    for n, m, w, a, c in os.getenv("CM_OW_STATES"):gmatch("(%w+):(%d+)/(%d+):(%d+):(%d+)") do
        STATES[#STATES + 1] = { name = n, ids = { tonumber(m), tonumber(w) }, first = tonumber(a), count = tonumber(c) }
    end
    local k = 1
    for v in os.getenv("CM_OW_DIVE"):gmatch("%x+") do DIVE[k] = tonumber(v, 16); k = k + 1 end
end
local pending, female, restart = nil, false, false
local function playerObj()
    for i = 0, 15 do
        local o = OBJECTS + i * 0x24
        if (emu:read32(o) & 0x10001) == 0x10001 then return o end
    end
end
if #STATES > 0 then
    emu:setBreakpoint(function()
        if not pending then return end
        emu:writeRegister("r0", playerObj()); emu:writeRegister("r1", pending)
        emu:writeRegister("pc", SET_GFX); pending = nil; restart = true
    end, FLAG_GET)
end
local function stateFrame(s)
    local b = playerSprite(); local at = 0x06010000 + (emu:read16(b + 4) & 0x3FF) * 32; local t = {}
    for k = 0, 511, 4 do t[#t + 1] = string.pack("<I4", emu:read32(at + k)) end
    local cur = table.concat(t)
    for i = 0, s.count - 1 do if ACT:sub((s.first + i) * 512 + 1, (s.first + i + 1) * 512) == cur then return i end end
end
local function statePal(s)
    local pal, want = (emu:read16(playerSprite() + 4) >> 12) & 15, s.name == "under" and DIVE or PAL
    for k = 1, 15 do
        local w = s.name == "under" and DIVE[k + 1] or PAL[k]
        if emu:read16(0x05000200 + pal * 32 + 2 * k) ~= w then return false end
    end
    return true
end
-- Decorating is a sprite of its own in the game, made by CreateObjectGraphicsSpriteWithTag(id, callback, x, y, subpriority, tag)
-- (0x08115BE0): a stub far down the stack calls it once, in place of one FlagGet, and leaves the sprite id in the mailbox.
local CREATE, MAIL, decoId = 0x08115BE1, nil, nil
local function decoStub(id)
    local at = (emu:readRegister("sp") - 0x600) & ~3
    MAIL = at + 0x40
    local code = { 0xB500, 0xB082, 0x2000, 0x9000, 0x480A, 0x9001, 0x480A, 0x4684, 0x480A, 0x4686, 0x480A, 0x490B, 0x2278, 0x2328,
                   0x4760, 0x46C0, 0x4909, 0x6008, 0x2000, 0xB002, 0xBC02, 0x4708 }
    for i, h in ipairs(code) do emu:write16(at + 2 * (i - 1), h) end
    -- literals from +0x30: each ldr rX,[pc] below is patched to its own slot
    local lits, slots = { 0xFFFF, CREATE, (at + 0x20) | 1, id, 0x0, MAIL }, { 4, 6, 8, 10, 11, 16 }
    local regs = { 0, 0, 0, 0, 1, 1 }
    for i, k in ipairs(slots) do
        local pcv = (at + 2 * k + 4) & ~3
        emu:write32(at + 0x44 + 4 * (i - 1), lits[i])
        emu:write16(at + 2 * k, 0x4800 | (regs[i] << 8) | ((at + 0x44 + 4 * (i - 1) - pcv) >> 2))
    end
    emu:write32(at + 0x44 + 16, 0x08004141)     -- SpriteCallbackDummy (sprite.c, a bare bx lr)
    emu:write32(MAIL, 0xFFFFFFFF)
    return at | 1
end
local MOVES, sT0, sI, sBad, sSeen = { "DOWN", "RIGHT", "UP", "LEFT" }, nil, 1, {}, {}
local decoPending
if #STATES > 0 then
    emu:setBreakpoint(function()
        if not decoPending then return end
        emu:writeRegister("pc", decoStub(decoPending) & ~1); decoPending = nil
    end, FLAG_GET)
end
local function runDeco(s, dt, f)
    if dt == 1 then decoPending = s.ids[female and 2 or 1]
    elseif dt == 12 then
        decoId = emu:read32(MAIL)
        emu:screenshot(("%s_state_%s.png"):format(SHOTS, s.name))
        local real = playerSprite
        playerSprite = function() return GSPRITES + (decoId & 63) * SPRITE_SIZE end
        s.stand, s.pal = stateFrame(s), statePal(s); playerSprite = real
        H.assertTrue(("deco: the game's own sprite %d, frame %s of the character's own sheet, its palette %s"):format(
            decoId, tostring(s.stand), tostring(s.pal)), decoId < 64 and s.stand ~= nil and s.pal)
        sI, sT0 = sI + 1, f
        if sI > #STATES then H.finish() end
    end
    return true
end
local function runStates(f)      -- true while it is at work
    if #STATES == 0 then return false end
    if not sT0 then sT0 = f; female = emu:read16(playerObj() + 4) == 89 end
    local s, dt = STATES[sI], f - sT0
    if not s then return false end
    if s.name == "deco" then return runDeco(s, dt, f) end
    if restart and dt > 1 and s.count < 9 then      -- the engine starts these states with StartSpriteAnim(sprite, 0)
        local b = playerSprite(); restart = false
        emu:write8(b + 0x2A, 0); emu:write8(b + 0x3F, emu:read8(b + 0x3F) | 4)   -- animNum, animBeginning
    end
    if dt == 1 then pending = s.ids[female and 2 or 1]; sBad, sSeen = {}, {}
    elseif dt == 20 then
        emu:screenshot(("%s_state_%s.png"):format(SHOTS, s.name))
        s.stand, s.pal, s.gfx = stateFrame(s), statePal(s), emu:read16(playerObj() + 4)
    elseif dt >= 24 and dt < 24 + 4 * 26 and s.count >= 9 then
        local k = (dt - 24) // 26 + 1; local r = (dt - 24) % 26
        if r == 0 then emu:addKey(K[MOVES[k]]) elseif r == 14 then emu:clearKey(K[MOVES[k]]) end
        if r > 3 then
            local i = stateFrame(s)
            if i then sSeen[i] = true else sBad[#sBad + 1] = MOVES[k] .. r end
        end
        if r == 8 then emu:screenshot(("%s_state_%s_%s.png"):format(SHOTS, s.name, MOVES[k])) end
    elseif dt == 24 + 4 * 26 then
        local n = 0; for _ in pairs(sSeen) do n = n + 1 end
        H.assertTrue(("%s: graphics id %d, frame %s of the character's own sheet, its palette %s; moving: %d frames seen, stray %s"):format(
            s.name, s.gfx or -1, tostring(s.stand), tostring(s.pal), n, #sBad == 0 and "none" or table.concat(sBad, " ", 1, math.min(6, #sBad))),
            s.stand ~= nil and s.pal and s.gfx == s.ids[female and 2 or 1] and #sBad == 0 and (s.count < 9 or n >= 3))
        sI, sT0 = sI + 1, f
        if sI > #STATES then H.finish() end
    end
    return true
end

-- ---- type the code (cm_cheat_ui_test.lua's lowercase grid and timing) ----
local ROWS = { "abcdef,", "ghijkl.", "mnopqrs", "tuvwxyz" }
local function findKey(ch)
    for r, row in ipairs(ROWS) do
        local c = row:find(ch, 1, true)
        if c then return r - 1, c - 1 end
    end
    error("char not on lowercase page: " .. ch)
end
local steps = {}
local function add(key, wait) steps[#steps + 1] = { key, wait or 16 } end
for _ = 1, 10 do add(K.B) end
local cr, cc = 0, 0
for i = 1, #code do
    local r, c = findKey(code:sub(i, i))
    while cr < r do add(K.DOWN) cr = cr + 1 end
    while cr > r do add(K.UP) cr = cr - 1 end
    while cc < c do add(K.RIGHT) cc = cc + 1 end
    while cc > c do add(K.LEFT) cc = cc - 1 end
    add(K.A)
end
add(K.START, 24)
add(K.A)
local at = 30
for _, st in ipairs(steps) do
    local key, when = st[1], at
    H.onFrame(function(f) if f == when then H.press(key, 6) end end)
    at = at + st[2]
end
local tEnd = at
-- The A mash ends on the starter's nickname screen: START + A leaves it, then B
-- (A at the desk would reopen it).
H.mash(K.A, tEnd + 60, tEnd + 1400, 40)
H.onFrame(function(f)
    if f == tEnd + 1450 then H.press(K.START, 6) end
    if f == tEnd + 1490 then H.press(K.A, 6) end
end)
H.mash(K.B, tEnd + 1530, tEnd + 2300, 40)

-- ---- after the script: the look, then a walk in each direction ----
local walk = { { "DOWN", 40 }, { "RIGHT", 40 }, { "UP", 40 }, { "LEFT", 40 } }
local CHECK_AT, GAP, TURN = tEnd + 2400, 30, 3
local got, bad, si, t0, runSeen = {}, {}, 1, nil, false

H.onFrame(function(f)
    if f == CHECK_AT then
        local hit = vramFrames()
        emu:screenshot(SHOTS .. "_stand.png")
        H.log(("after the script: flag=%s char=%d frame=%s"):format(tostring(H.flagGet(FLAG_CM)),
              H.varGet(VAR_CHAR), hit and table.concat(hit, "+") or "none"))
        H.assertTrue("the player's object was found", playerSprite() ~= nil)
        if expectMode == "off" then
            H.assertTrue("mode stays off", not H.flagGet(FLAG_CM))
            H.assertTrue("the player is not drawn with the character's art", hit == nil)
            H.finish()
            return
        end
        H.assertTrue("mode on", H.flagGet(FLAG_CM))
        if NATIVE_IMAGES then
            H.assertEq("the sprite uses the native costume's images table",
                       emu:read32(playerSprite() + 12), NATIVE_IMAGES)
            H.finish()
            return
        end
        H.assertTrue("right after activation VRAM holds one of the character's frames", hit ~= nil)
        H.assertTrue("and the palette is the character's", paletteOk())
        t0 = f + 1
    elseif t0 and #STATES > 0 then
        runStates(f)
    elseif t0 and si <= #walk and f >= t0 then
        local dir, hold = walk[si][1], walk[si][2]
        local dt = f - t0
        if dt == 0 then
            emu:addKey(K[dir])
        elseif dt <= hold then
            if dt > TURN then
                local hit = vramFrames()
                local ok = hit and (contains(hit, WALK[dir][1]) or contains(hit, WALK[dir][2])
                                    or contains(hit, WALK[dir][3]) or contains(hit, RUN[dir][1]))
                if not ok then bad[#bad + 1] = ("%s:%s"):format(dir, hit and table.concat(hit, "+") or "x") end
                if hit then
                    for _, v in ipairs(hit) do
                        if v == WALK[dir][2] or v == WALK[dir][3] then got[dir] = true end
                    end
                end
            end
            if dt == hold // 2 then emu:screenshot(("%s_%d_%s.png"):format(SHOTS, si, dir)) end
        elseif dt == hold + 1 then
            emu:clearKey(K[dir])
        elseif dt >= hold + GAP then
            si, t0 = si + 1, f + 1
            if si > #walk then
                H.assertTrue("every sample shows its own direction's frame (stray: "
                             .. (#bad == 0 and "none" or table.concat(bad, " ")) .. ")", #bad == 0)
                for _, d in ipairs({ "DOWN", "RIGHT", "UP", "LEFT" }) do
                    H.assertTrue(("walk %s: a step frame was drawn"):format(d), got[d])
                end
                H.finish()
            end
        end
    end
end)

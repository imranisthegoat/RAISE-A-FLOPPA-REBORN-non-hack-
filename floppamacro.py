import time
import ctypes
import cv2
import numpy as np
import mss
import keyboard

# Windows API constants for raw relative mouse movement
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

def move_camera_fast(dx, dy):
    steps = max(1, int(max(abs(dx), abs(dy)) / 8))
    step_x = int(round(dx / steps))
    step_y = int(round(dy / steps))
    if step_x == 0 and abs(dx) >= 1:
        step_x = 1 if dx > 0 else -1
    if step_y == 0 and abs(dy) >= 1:
        step_y = 1 if dy > 0 else -1
    for _ in range(steps):
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_MOVE, step_x, step_y, 0, 0)

def fast_click():
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

def update_key(key, should_press, current_state):
    if should_press and not current_state:
        keyboard.press(key)
        return True
    elif not should_press and current_state:
        keyboard.release(key)
        return False
    return current_state

def find_floppa_by_stack(sct, monitor, body_offset_y, show_debug=False):
    img = np.array(sct.grab(monitor))
    small_bgr = cv2.resize(img[:, :, :3], (0, 0), fx=0.5, fy=0.5, interpolation=cv2.INTER_NEAREST)
    hsv = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2HSV)
    
    h_small, w_small = small_bgr.shape[:2]
    
    # 1. Exact Deep Purple for "Happiness:" (Hue 134-152, high saturation >= 180)
    # Filters out pastel/light purple baby Floppa labels like "Biscuit"
    purple_mask = cv2.inRange(hsv, np.array([134, 180, 140]), np.array([152, 255, 255]))
    
    # Connect letters of "Happiness: XX%" horizontally
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (14, 3))
    connected_purple = cv2.dilate(purple_mask, kernel, iterations=1)
    
    # 2. Pure White mask ("Health:" and normal "Hunger:")
    white_mask = cv2.inRange(hsv, np.array([0, 0, 225]), np.array([180, 40, 255]))
    
    # 3. Overfed Green mask (when "Hunger: >100%" turns green)
    green_mask = cv2.inRange(hsv, np.array([40, 100, 150]), np.array([80, 255, 255]))
    
    # Combine white + green for the middle "Hunger:" line
    hunger_valid_mask = cv2.bitwise_or(white_mask, green_mask)
    
    contours, _ = cv2.findContours(connected_purple, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
    candidates = []
    
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        
        # Ignore screen edges / HUD
        if x < w_small * 0.08 or (x + w) > w_small * 0.92 or y < h_small * 0.05 or y > h_small * 0.85:
            continue
            
        # "Happiness: XX%" is always wide (at least 5.0x wider than its height)
        if w < 55 or h < 4 or w < (h * 5.0):
            continue

        # Define the 2 stacked rows directly above "Happiness:":
        # Row 2 (Middle - Hunger): directly above purple bar (1.4x height)
        mid_y1 = max(0, y - int(h * 1.4))
        mid_y2 = max(1, y - 1)
        
        # Row 1 (Top - Health): above Hunger (another 1.5x height up)
        top_y1 = max(0, y - int(h * 2.9))
        top_y2 = max(1, mid_y1)
        
        mid_region = hunger_valid_mask[mid_y1:mid_y2, x:x + w]
        top_region = white_mask[top_y1:top_y2, x:x + w]
        
        if mid_region.size == 0 or top_region.size == 0:
            continue
            
        # BOTH rows above must contain text pixels (eliminates single-line baby Floppa nameplates)
        mid_pixels = np.count_nonzero(mid_region)
        top_pixels = np.count_nonzero(top_region)
        
        if mid_pixels >= 12 and top_pixels >= 12:
            candidates.append((y, x, w, h))
            
    best_target = None
    if candidates:
        # Always choose the topmost valid 3-row stack on screen
        candidates.sort(key=lambda item: item[0])
        y, x, w, h = candidates[0]
        
        fx, fy, fw, fh = x * 2, y * 2, w * 2, h * 2
        scaled_offset = int(body_offset_y * (fh / 22.0))
        target_x = fx + (fw // 2)
        target_y = fy + fh + scaled_offset
        best_target = (target_x, target_y, fw, (x, y, w, h))
            
    if show_debug:
        if best_target:
            tx, ty, _, (bx, by, bw, bh) = best_target
            # Draw box around full 3-line stat block
            cv2.rectangle(small_bgr, (bx, max(0, by - int(bh * 2.8))), (bx + bw, by + bh), (0, 255, 0), 2)
            cv2.circle(small_bgr, (tx // 2, ty // 2), 6, (0, 0, 255), -1)
        cv2.imshow("Floppa Tracker Debug (Press F8 to close)", small_bgr)
        cv2.waitKey(1)
    else:
        cv2.destroyAllWindows()

    if best_target:
        return best_target[0], best_target[1], best_target[2]
    return None

def main():
    print("========================================")
    print("Floppa 3-Stack Signature Tracker Loaded!")
    print("1. Enable Shift Lock in Roblox (Left Ctrl)")
    print("Press [F6] to Start / Pause")
    print("Press [F8] to Toggle Visual Debug Window")
    print("Press [Up/Down Arrows] to adjust aim height")
    print("Press [F7] to Exit")
    print("========================================")
    
    running = False
    show_debug = False
    keys = {'w': False, 'a': False, 'd': False}
    body_offset_y = 85
    
    smooth_x = None
    smooth_y = None
    EMA_ALPHA = 0.45
    
    FAST_TURN = 0.24
    LOCKED_TURN = 0.09
    MAX_TURN = 70
    DEADZONE = 38
    WALK_THRESHOLD_W = 155 

    with mss.MSS() as sct:
        monitor = sct.monitors[1]
        center_x = monitor["width"] // 2
        center_y = monitor["height"] // 2
        
        try:
            while True:
                loop_start = time.perf_counter()
                
                if keyboard.is_pressed('F7'):
                    print("Exiting macro...")
                    break
                    
                if keyboard.is_pressed('F6'):
                    running = not running
                    if not running:
                        for k in keys:
                            keys[k] = update_key(k, False, keys[k])
                        smooth_x, smooth_y = None, None
                    print(f"Macro {'STARTED' if running else 'PAUSED'}")
                    time.sleep(0.3)

                if keyboard.is_pressed('F8'):
                    show_debug = not show_debug
                    print(f"Debug Window: {'ON' if show_debug else 'OFF'}")
                    time.sleep(0.3)

                if keyboard.is_pressed('up'):
                    body_offset_y = max(10, body_offset_y - 10)
                    print(f"Aim Offset Y: {body_offset_y} (Higher)")
                    time.sleep(0.15)

                if keyboard.is_pressed('down'):
                    body_offset_y += 10
                    print(f"Aim Offset Y: {body_offset_y} (Lower)")
                    time.sleep(0.15)
                    
                if running or show_debug:
                    result = find_floppa_by_stack(sct, monitor, body_offset_y, show_debug)
                    
                    if running:
                        if result is not None:
                            raw_x, raw_y, text_w = result
                            
                            if smooth_x is None:
                                smooth_x, smooth_y = float(raw_x), float(raw_y)
                            else:
                                smooth_x = (EMA_ALPHA * raw_x) + ((1 - EMA_ALPHA) * smooth_x)
                                smooth_y = (EMA_ALPHA * raw_y) + ((1 - EMA_ALPHA) * smooth_y)
                            
                            error_x = smooth_x - center_x
                            error_y = smooth_y - center_y
                            
                            gain_x = LOCKED_TURN if abs(error_x) < 140 else FAST_TURN
                            gain_y = LOCKED_TURN if abs(error_y) < 120 else FAST_TURN
                            
                            move_x = 0
                            if abs(error_x) > DEADZONE:
                                move_x = max(-MAX_TURN, min(MAX_TURN, error_x * gain_x))
                                
                            move_y = 0
                            if abs(error_y) > DEADZONE:
                                move_y = max(-MAX_TURN, min(MAX_TURN, error_y * gain_y))
                                
                            if move_x != 0 or move_y != 0:
                                move_camera_fast(move_x, move_y)
                                
                            facing_floppa = abs(error_x) < 260
                            far_away = text_w < WALK_THRESHOLD_W
                            keys['w'] = update_key('w', facing_floppa and far_away, keys['w'])
                            
                            close_up = not far_away
                            keys['a'] = update_key('a', close_up and error_x < -90, keys['a'])
                            keys['d'] = update_key('d', close_up and error_x > 90, keys['d'])
                        else:
                            smooth_x, smooth_y = None, None
                            for k in keys:
                                keys[k] = update_key(k, False, keys[k])
                            move_camera_fast(32, 0)
                        
                        fast_click()
                
                elapsed = time.perf_counter() - loop_start
                if elapsed < 0.05:
                    time.sleep(0.05 - elapsed)
        finally:
            for k in keys:
                keyboard.release(k)
            cv2.destroyAllWindows()

if __name__ == "__main__":
    main()

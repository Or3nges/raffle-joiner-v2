import pyautogui
import time
import numpy as np
from scipy.ndimage import label, find_objects

# Define target colors and tolerance
TARGET_COLOR1 = np.array([22, 160, 133])  # #1abc9c in RGB
TARGET_COLOR2 = np.array([52, 152, 219])  # #3498db in RGB
TOLERANCE = 10  # Allowable deviation for each RGB channel

def find_button_center(image, target_color, tolerance):
    """
    Finds clusters of pixels in the screenshot matching the target color (within tolerance)
    and returns the center (x, y) of the largest cluster.
    """
    # Convert the screenshot to a NumPy array (RGB format)
    img_np = np.array(image)
    
    # Create a mask of pixels that are within the tolerance of the target color
    mask = np.all(np.abs(img_np - target_color) <= tolerance, axis=2)
    
    # Label connected regions in the mask
    labeled_array, num_features = label(mask)
    if num_features == 0:
        return None

    # Use find_objects to get the bounding box slices for each connected component
    slices = find_objects(labeled_array)
    
    max_area = 0
    best_center = None

    # Iterate over each connected component to find the largest one
    for i, slice_tuple in enumerate(slices, start=1):
        if slice_tuple is None:
            continue
        component = (labeled_array[slice_tuple] == i)
        area = np.sum(component)
        if area > max_area:
            max_area = area
            # Compute bounding box coordinates
            y_start, y_end = slice_tuple[0].start, slice_tuple[0].stop
            x_start, x_end = slice_tuple[1].start, slice_tuple[1].stop
            center_x = (x_start + x_end) // 2
            center_y = (y_start + y_end) // 2
            best_center = (center_x, center_y)
    
    return best_center

def click_at_center(pos):
    """Performs a normal click at the given (x, y) coordinate."""
    x, y = pos
    pyautogui.click(x, y)
    print(f"Clicked at position: ({x}, {y})")

def ctrl_click_at_center(pos):
    """Simulates a CTRL+click at the given (x, y) coordinate to open in a new tab."""
    x, y = pos
    pyautogui.keyDown('ctrl')
    pyautogui.click(x, y)
    pyautogui.keyUp('ctrl')
    print(f"CTRL+clicked at position: ({x}, {y}) to open in a new tab.")

def search_and_click(target_color, max_attempts=5):
    """
    Searches for the target_color on screen.
    If not found, presses SPACE and rechecks up to max_attempts.
    Returns the found position (x, y) or None if still not found.
    """
    attempt = 0
    while attempt < max_attempts:
        screenshot = pyautogui.screenshot()
        pos = find_button_center(screenshot, target_color, TOLERANCE)
        if pos is not None:
            return pos
        else:
            print(f"Target color {target_color} not found; pressing SPACE (attempt {attempt+1}/{max_attempts}).")
            #pyautogui.press("space")
            time.sleep(1)
            attempt += 1
    return None


def step4_click_target_color():
    """
    Step 4: Waits 20 seconds then searches for the target color cluster (#3498db)
    and clicks at its center if found.
    """
    print("Step 4: Waiting 20 seconds before searching for target color cluster (#3498db)...")
    time.sleep(2)  # Wait 20 seconds as per the working code
    screenshot = pyautogui.screenshot()
    center = find_button_center(screenshot, TARGET_COLOR2, TOLERANCE)
    if center:
        x, y = center
        pyautogui.click(x, y)
        print(f"Clicked at the center of the target color cluster at ({x}, {y})")
    else:
        print("Target color cluster (#3498db) not found on screen.")


def step4_click_target_color_color():
    """
    Step 4: Waits 20 seconds then searches for the target color cluster (#3498db)
    and clicks at its center if found, only within the defined bounding box.
    Coordinates:
    - Top-left: (1251, 180)
    - Top-right: (1565, 178)
    - Bottom-left: (1230, 1200)
    - Bottom-right: (1563, 1200)
    """
    print("Step 4: Waiting 20 seconds before searching for target color cluster (#3498db)...")
    time.sleep(2)  # Wait 20 seconds as per the working code

    # Define the bounding box coordinates (x1, y1, x2, y2)
    x1, y1 = 1230, 178   # Bottom-left (adjusted for min x/y)
    x2, y2 = 1565, 1200 # Top-right (max x/y)

    # Take a screenshot of ONLY the bounding box region
    screenshot = pyautogui.screenshot(region=(x1, y1, x2 - x1, y2 - y1))

    # Find the target color within the bounded region
    center = find_button_center(screenshot, TARGET_COLOR2, TOLERANCE)
    
    if center:
        # Adjust coordinates to global screen position
        x, y = center
        global_x = x1 + x
        global_y = y1 + y
        pyautogui.click(global_x, global_y)
        print(f"Clicked at the center of the target color cluster at ({global_x}, {global_y})")
    else:
        print("Target color cluster (#3498db) not found in the specified region.")

def main():
    print("Automation started. Ensure your browser is focused and on the /raffles page.")
    while True:
        time.sleep(2)
        step4_click_target_color()
        time.sleep(1)  # Wait a second after clicking

        # Step 1: Look for #1abc9c on the /raffles page
        pos1 = search_and_click(TARGET_COLOR1, max_attempts=3)
        if pos1 is None:
            print("Target color #1abc9c not found after 3 attempts; refreshing the page.")
            pyautogui.press("f5")
            time.sleep(3)  # Wait for the page to refresh
            step4_click_target_color()
            time.sleep(61)
            continue

        # Step 2: CTRL+click the found element to open it in a new tab
        ctrl_click_at_center(pos1)
        time.sleep(1)  # Wait a second after clicking

        # Step 3: Switch to the new tab (simulate Ctrl+Tab)
        pyautogui.hotkey('ctrl', 'tab')
        time.sleep(2)  # Wait for the new tab to load

        # Step 4: On new tab, use the working code to search for and click #3498db
        step4_click_target_color_color()
        time.sleep(5)
        

        # Step 5: Close the current tab (simulate Ctrl+W) to return to the raffles page
        pyautogui.hotkey('ctrl', 'w')
        time.sleep(3)
        pyautogui.press("f5")
        time.sleep(3)
        print("Closed the new tab. Restarting loop.\n")

if __name__ == '__main__':
    main()

import time
import random
import re
import sys
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from stem import Signal
from stem.control import Controller

# --- Human Behavior Simulation ---
def human_like_sleep(min_seconds, max_seconds):
    time.sleep(random.uniform(min_seconds, max_seconds))

def print_persistent_counter(counter):
    sys.stdout.write(f"\r[Won Raffles]: {counter} ")
    sys.stdout.flush()

def smooth_scroll(driver, pixels):
    driver.execute_script(f"window.scrollBy(0, {pixels});")

# --- Tor / Proxy ---
TOR_SOCKS_PROXY = "socks5://127.0.0.1:9050"
TOR_CONTROL_PORT = 9051
TOR_PASSWORD = "MySecretPassword123"

def rotate_tor_ip():
    """Rotate Tor IP using NEWNYM signal."""
    try:
        with Controller.from_port(port=TOR_CONTROL_PORT) as controller:
            controller.authenticate(password=TOR_PASSWORD)
            controller.signal(Signal.NEWNYM)
        print("[INFO] Tor IP rotated.")
        human_like_sleep(3, 5)  # wait a bit for new circuit
    except Exception as e:
        print(f"[WARN] Could not rotate Tor IP: {e}")
        human_like_sleep(5, 7)

def create_driver():
    """Create Chrome driver configured to use Tor SOCKS proxy."""
    options = uc.ChromeOptions()
    options.add_argument("--window-size=1920,1080")
    options.add_argument('--disable-popup-blocking')
    options.add_argument('--no-first-run')
    options.add_argument('--no-service-autorun')
    options.add_argument('--password-store=basic')
    options.add_argument(f'--proxy-server={TOR_SOCKS_PROXY}')
    options.add_argument(f'--user-data-dir=C:\\MyChromeBot')
    return uc.Chrome(options=options)

# --- Main Bot ---
print("--- Scrap.TF Raffle Bot with Tor Rotation (Captcha handling) ---")
driver = create_driver()

try:
    last_counter = None
    raffles_entered_since_break = 0

    while True:
        driver.get('https://scrap.tf/raffles')
        human_like_sleep(3, 5)

        smooth_scroll(driver, random.randint(200, 500))
        human_like_sleep(1, 3)
        smooth_scroll(driver, random.randint(-300, -100))
        human_like_sleep(1, 2)

        # --- Update Counter ---
        try:
            counter_elem = driver.find_element(By.CSS_SELECTOR, 'span.user-notices-count')
            counter = counter_elem.text.strip()
            if counter != last_counter:
                print_persistent_counter(counter)
                last_counter = counter
        except NoSuchElementException:
            counter = "?"
        print_persistent_counter(counter)

        # --- Won raffles ---
        won_raffle_ids = set()
        try:
            won_panels = driver.find_elements(By.XPATH, "//div[contains(@class, 'panel-info') and .//div[contains(text(), 'Raffles you won')]]//a[starts-with(@href, '/raffles/')]")
            for a in won_panels:
                href = a.get_attribute('href')
                if match := re.search(r'/raffles/([A-Z0-9]+)', href):
                    won_raffle_ids.add(match.group(1))
        except Exception:
            pass

        # --- New raffles ---
        raffle_links = [a.get_attribute('href') for a in driver.find_elements(By.CSS_SELECTOR, '.panel-raffle:not(.raffle-entered) .raffle-name a[href^="/raffles/"]') if a.is_displayed()]
        filtered_links = []
        for link in raffle_links:
            if (match := re.search(r'/raffles/([A-Z0-9]+)', link)) and match.group(1) not in won_raffle_ids:
                filtered_links.append(link)

        if not filtered_links:
            print("\nNo new raffles found. Waiting longer before next scan...")
            human_like_sleep(30, 40)
            continue

        # --- Enter raffles ---
        for link in filtered_links:
            driver.execute_script("window.open(arguments[0], '_blank');", link)
            driver.switch_to.window(driver.window_handles[-1])

            success = False
            while not success:
                try:
                    # Poll for Enter Raffle button
                    enter_button = None
                    for _ in range(20):  # 10 seconds max
                        possible_buttons = driver.find_elements(By.CSS_SELECTOR, 'button.btn-info.btn-lg')
                        for btn in possible_buttons:
                            if 'Enter Raffle' in btn.text and btn.is_enabled():
                                enter_button = btn
                                break
                        if enter_button:
                            break
                        time.sleep(0.5)

                    if not enter_button:
                        print(f"No enabled Enter Raffle button found for {link}")
                        break

                    # Click Enter
                    smooth_scroll(driver, random.randint(100, 200))
                    human_like_sleep(1, 3)
                    actions = ActionChains(driver)
                    actions.move_to_element(enter_button).pause(random.uniform(0.6, 1.5)).click().perform()
                    human_like_sleep(1, 1.5)

                    # Check if Leave button exists
                    try:
                        WebDriverWait(driver, 3).until(
                            EC.presence_of_element_located((By.ID, 'raffle-leave'))
                        )
                        # Success
                        if match := re.search(r'/raffles/([A-Z0-9]+)', link):
                            print(f"\nSuccessfully entered raffle: {match.group(1)}")
                        raffles_entered_since_break += 1
                        success = True
                    except TimeoutException:
                        # Captcha detected
                        print("[Captcha detected] Rotating Tor IP and retrying...")
                        rotate_tor_ip()
                        driver.get(link)
                        human_like_sleep(2, 4)

                except Exception as e:
                    print(f"\nAn unexpected error occurred entering {link}: {type(e).__name__}")
                    human_like_sleep(2, 4)

            # --- Cleanup ---
            if len(driver.window_handles) > 1:
                driver.close()
            driver.switch_to.window(driver.window_handles[0])
            human_like_sleep(2, 5)

        print("\nCycle complete. Waiting before next scan...")
        human_like_sleep(45, 120)

except KeyboardInterrupt:
    print("\nExiting on user request.")
finally:
    if 'driver' in locals() and driver:
        driver.quit()

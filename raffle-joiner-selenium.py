import sys
import time
import random
import re
from typing import Set, List

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException

class RaffleBot:
    def __init__(self):
        self.user_data_dir = r'C:\MyChromeBot'
        self.base_url = 'https://scrap.tf/raffles'
        self.driver = None
        self.last_counter = None
        self.raffles_entered_since_break = 0

    def _setup_driver(self) -> uc.Chrome:
        options = uc.ChromeOptions()
        options.add_argument(f'--user-data-dir={self.user_data_dir}')
        options.add_argument("--window-size=1920,1080")
        options.add_argument('--disable-popup-blocking')
        options.add_argument('--no-first-run')
        options.add_argument('--no-service-autorun')
        options.add_argument('--password-store=basic')
        
        print("--- Scrap.TF Raffle Bot (Optimized Logic) ---")
        print(f"Using isolated profile: {self.user_data_dir}")
        print("-" * 40)
        
        return uc.Chrome(options=options)

    def _human_like_sleep(self, min_seconds: float, max_seconds: float) -> None:
        time.sleep(random.uniform(min_seconds, max_seconds))

    def _print_persistent_counter(self, counter: str) -> None:
        sys.stdout.write(f"\r[Won Raffles]: {counter} ")
        sys.stdout.flush()

    def _smooth_scroll(self, pixels: int) -> None:
        if self.driver:
            self.driver.execute_script(f"window.scrollBy(0, {pixels});")

    def _scroll_to_bottom(self) -> None:
        print("[First run] Scrolling to bottom until 'That's all, no more!' is visible...")
        while True:
            last_height = self.driver.execute_script("return document.body.scrollHeight")
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(3)
            new_height = self.driver.execute_script("return document.body.scrollHeight")
            
            if new_height == last_height:
                try:
                    pagination_done = self.driver.find_element(
                        By.XPATH, 
                        "//div[contains(@class, 'panel-body') and contains(@class, 'raffle-pagination-done') and contains(text(), \"That's all, no more!\")]"
                    )
                    if pagination_done.is_displayed():
                        print("Reached the bottom: 'That's all, no more!' found and visible.")
                        break
                except NoSuchElementException:
                    pass
                
                print("No more content loading and no pagination indicator found. Assuming we've reached the bottom.")
                break
            else:
                print(f"Page height increased from {last_height}px to {new_height}px, continuing to load more content...")

    def _update_stats(self) -> None:
        try:
            counter_elem = self.driver.find_element(By.CSS_SELECTOR, 'span.user-notices-count')
            counter = counter_elem.text.strip()
            if counter != self.last_counter:
                self._print_persistent_counter(counter)
                self.last_counter = counter
        except NoSuchElementException:
            counter = "?"
        
        try:
            open_raffles_elem = self.driver.find_element(By.XPATH, "//div[@class='raffle-list-stat']//h1")
            open_raffles_count = open_raffles_elem.text.strip()
            print(f"[Open Raffles Entered]: {open_raffles_count}")
        except NoSuchElementException:
            print("[Open Raffles Entered]: Not found")
        
        self._print_persistent_counter(counter)

    def _get_won_raffle_ids(self) -> Set[str]:
        won_ids = set()
        try:
            won_panels = self.driver.find_elements(
                By.XPATH, 
                "//div[contains(@class, 'panel-info') and .//div[contains(text(), 'Raffles you won')]]//a[starts-with(@href, '/raffles/')]"
            )
            for a in won_panels:
                href = a.get_attribute('href')
                if match := re.search(r'/raffles/([A-Z0-9]+)', href):
                    won_ids.add(match.group(1))
        except Exception:
            pass
        return won_ids

    def _get_available_raffles(self, won_ids: Set[str]) -> List[str]:
        raffle_links = [
            a.get_attribute('href') 
            for a in self.driver.find_elements(By.CSS_SELECTOR, '.panel-raffle:not(.raffle-entered) .raffle-name a[href^="/raffles/"]') 
            if a.is_displayed()
        ]
        
        filtered_links = []
        for link in raffle_links:
            if (match := re.search(r'/raffles/([A-Z0-9]+)', link)) and match.group(1) not in won_ids:
                filtered_links.append(link)
        return filtered_links

    def _process_single_raffle(self, link: str) -> None:
        self.driver.execute_script("window.open(arguments[0], '_blank');", link)
        self.driver.switch_to.window(self.driver.window_handles[-1])
        
        enter_button = None
        try:
            max_wait_seconds = 10
            for _ in range(max_wait_seconds * 2): 
                possible_buttons = self.driver.find_elements(By.CSS_SELECTOR, 'button.btn-info.btn-lg')
                for btn in possible_buttons:
                    if 'Enter Raffle' in btn.text and btn.is_enabled():
                        enter_button = btn
                        break 
                if enter_button:
                    break 
                time.sleep(0.5)

            if enter_button:
                self._smooth_scroll(random.randint(100, 200))
                self._human_like_sleep(1, 3)
                
                actions = ActionChains(self.driver)
                actions.move_to_element(enter_button).pause(random.uniform(0.6, 1.5)).click().perform()

                wait = WebDriverWait(self.driver, 10)
                wait.until(EC.presence_of_element_located((By.ID, 'raffle-leave')))
                
                if match := re.search(r'/raffles/([A-Z0-9]+)', link):
                    print(f"\nSuccessfully entered raffle: {match.group(1)}")
                
                self.raffles_entered_since_break += 1
            else:
                print(f"\nCould not enter {link}. No enabled 'Enter Raffle' button found after 10 seconds.")

        except Exception as e:
            print(f"\nAn unexpected error occurred entering {link}: {type(e).__name__}")
        
        finally:
            if len(self.driver.window_handles) > 1:
                self.driver.close()
            self.driver.switch_to.window(self.driver.window_handles[0])
            self._human_like_sleep(2, 5)

    def run(self) -> None:
        self.driver = self._setup_driver()
        first_run = True
        
        try:
            while True:
                self.driver.get(self.base_url)
                self._human_like_sleep(3, 5)

                if first_run:
                    self._scroll_to_bottom()
                    first_run = False
                else:
                    self._smooth_scroll(random.randint(200, 500))
                    self._human_like_sleep(1, 3)
                    self._smooth_scroll(random.randint(-300, -100))
                    self._human_like_sleep(1, 2)

                self._update_stats()
                won_ids = self._get_won_raffle_ids()
                filtered_links = self._get_available_raffles(won_ids)

                if not filtered_links:
                    print("\nNo new raffles found. Waiting longer before next scan...")
                    self._human_like_sleep(30, 40)
                    continue

                for link in filtered_links:
                    self._process_single_raffle(link)
                
                print("\nCycle complete. Waiting before next scan...")
                self._human_like_sleep(45, 120)

        except KeyboardInterrupt:
            print("\nExiting on user request.")
        finally:
            if self.driver:
                self.driver.quit()

if __name__ == "__main__":
    bot = RaffleBot()
    bot.run()

// pump_controller.ino — DrinkMoreWaterinator v1
// Dummer Serial-Worker für Uno R3 + L293D-Motor-Shield (TC-9072484).
// Das Gehirn läuft auf dem Mac (Agent + AGENTS.md) — hier nur Befehle ausführen.
//
// Protokoll (9600 Baud, Zeilen mit \n, Antworten mit \n):
//   PING             -> PONG
//   PUMP <ms> <duty> -> OK PUMP <ms> <duty>   ... nach Ende: DONE <ms>
//   STOP             -> OK STOP               (+ DONE <rest_ms> falls Shot abgebrochen)
//   sonstiges        -> ERR UNKNOWN | ERR RANGE | ERR BUSY
//
// Sicherheit:
//   - Hard-Cap MAX_PUMP_MS pro Befehl (zweite Schranke neben dem Agent)
//   - Motor nur FORWARD (Pumpen-Richtung), nach jedem Shot automatisch AUS
//   - "Druck" (Duty) = Stotterbetrieb in Firmware: Zyklus CYCLE_MS,
//     duty% davon AN — timing-sicher, kein Serial-Jitter
//
// Motorport: M2 (wie im getesteten Beispiel). 12 V externes Netzteil am Shield.

#include <AFMotor.h>

AF_DCMotor motor(2);

const unsigned long MAX_PUMP_MS = 30000;  // Firmware-Hard-Cap
const unsigned long CYCLE_MS   = 1500;    // Stotter-Zyklus (wie Draft)
const uint8_t RUN_SPEED        = 255;     // Volllauf; Duty regelt AN/AUS-Anteil

bool           running      = false;
unsigned long  shot_total   = 0;   // Gesamtdauer des laufenden Shots (ms)
unsigned long  shot_end     = 0;   // millis()-Deadline
unsigned long  duty_pct     = 100; // AN-Anteil in %
unsigned long  cycle_start  = 0;

void pumpOff() {
  motor.run(RELEASE);
  running = false;
}

void setup() {
  Serial.begin(9600);
  motor.setSpeed(RUN_SPEED);
  motor.run(RELEASE);
  Serial.println("READY");   // Mac wartet darauf nach Öffnen des Ports
}

void loop() {
  if (running) tickPump();
  handleSerial();
}

// ---------------- Serial ----------------

void handleSerial() {
  static char buf[32];
  static uint8_t idx = 0;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      buf[idx] = 0;
      parse(buf);
      idx = 0;
    } else if (c != '\r' && idx < sizeof(buf) - 1) {
      buf[idx++] = c;
    }
  }
}

void parse(char *line) {
  if (strcmp(line, "PING") == 0) { Serial.println("PONG"); return; }

  if (strcmp(line, "STOP") == 0) {
    if (running) {
      unsigned long rest = shot_end > millis() ? shot_end - millis() : 0;
      pumpOff();
      Serial.println("OK STOP");
      Serial.print("DONE "); Serial.println(rest);
    } else {
      Serial.println("OK STOP");
    }
    return;
  }

  if (strncmp(line, "PUMP ", 5) == 0) {
    long ms   = strtol(line + 5, NULL, 10);
    char *sp  = strchr(line + 5, ' ');
    long duty = sp ? strtol(sp + 1, NULL, 10) : 100;
    if (ms <= 0 || ms > (long)MAX_PUMP_MS || duty <= 0 || duty > 100) {
      Serial.println("ERR RANGE");
      return;
    }
    if (running) { Serial.println("ERR BUSY"); return; }
    shot_total  = (unsigned long)ms;
    shot_end    = millis() + (unsigned long)ms;
    duty_pct    = (unsigned long)duty;
    cycle_start = millis();
    running     = true;
    Serial.print("OK PUMP "); Serial.print(ms);
    Serial.print(' '); Serial.println(duty);
    return;
  }

  Serial.println("ERR UNKNOWN");
}

// ---------------- Stotterbetrieb ----------------

void tickPump() {
  unsigned long now = millis();
  if (now >= shot_end) {
    pumpOff();
    Serial.print("DONE "); Serial.println(shot_total);
    return;
  }
  if (duty_pct >= 100) {          // Volllauf
    motor.run(FORWARD);
    return;
  }
  // Phase innerhalb des Zyklus: duty% AN, Rest AUS
  unsigned long phase = (now - cycle_start) % CYCLE_MS;
  unsigned long on_ms = CYCLE_MS * duty_pct / 100;
  if (phase < on_ms) motor.run(FORWARD);
  else               motor.run(RELEASE);
}

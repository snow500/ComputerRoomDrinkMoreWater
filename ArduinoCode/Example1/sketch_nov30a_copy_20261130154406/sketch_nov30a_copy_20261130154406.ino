// Adafruit Motor shield library
// this code is public domain, enjoy!
#include <AFMotor.h>
AF_DCMotor motor(2);
void setup()
{
Serial.begin(9600); 
// set up Serial library at 9600 bps
Serial.println("Motor test!");
// turn on motor
motor.setSpeed(200);
motor.run(RELEASE);
// initialize digital pin LED_BUILTIN as an output.
  pinMode(A0, OUTPUT);
}
void loop()
{

  digitalWrite(A0, HIGH);  // change state of the LED by setting the pin to the HIGH voltage level
  delay(1000);                      // wait for a second
  digitalWrite(A0, LOW);   // change state of the LED by setting the pin to the LOW voltage level
  delay(1000);                      // wait for a second

uint8_t i;
Serial.print("tick");
motor.run(FORWARD);
for (i=0; i<255; i++)
{
motor.setSpeed(i);
delay(10);
}
for (i=255; i!=0; i--)
{
motor.setSpeed(i);
delay(10);
}
Serial.print("tock");
motor.run(BACKWARD);
for (i=0; i<255; i++)
{
motor.setSpeed(i);
delay(10);
}
for (i=255; i!=0; i--)
{
motor.setSpeed(i);
delay(10);
}
Serial.print("tech");
motor.run(RELEASE);
delay(1000);
}
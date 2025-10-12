#include <SPI.h>
#include <ArduinoUniqueID.h>


// Frame markers for serial communication
const byte START_MARKER = 0xAA;
const byte END_MARKER = 0x55;

// Define pins for the ADC
const int CS_PIN = 52;     // CS pin brown
const int DRDY_PIN = 7;    // DRDY pin green
const int RESET_PIN = 5;   // Reset pin purple
const int START_PIN = 6;   // Start pin white

#define SPI_BUFFER_SIZE 4
#define OPCODE_NULL    ((uint8_t) 0x00)
#define OPCODE_RREG    ((uint8_t) 0x40)
#define OPCODE_WREG    ((uint8_t) 0x80)

// Register Addresses
#define DEV_ID_REG     0x00
#define STATUS1_REG    0x02
#define FILTER1_REG    0x09
#define CONFIG1_REG    0x06
#define CONFIG2_REG    0x07
#define CONFIG3_REG    0x08

uint8_t buildSPIarray(const uint8_t opcodeArray[], uint8_t byteArray[]) {
    const uint8_t frontPadBytes = 1;
    byteArray[frontPadBytes] = opcodeArray[0];
    byteArray[frontPadBytes + 1] = opcodeArray[1];
    return frontPadBytes + 2;
}

void spiSendReceiveArrays(uint8_t dataTx[], uint8_t dataRx[], uint8_t length) {
    SPI.beginTransaction(SPISettings(2000000, MSBFIRST, SPI_MODE1));
    digitalWrite(CS_PIN, LOW);
    delayMicroseconds(1);
    for(uint8_t i = 0; i < length; i++) {
        dataRx[i] = SPI.transfer(dataTx[i]);
    }
    digitalWrite(CS_PIN, HIGH);
    SPI.endTransaction();
}

uint8_t readSingleRegister(uint8_t address) {
    uint8_t dataTx[SPI_BUFFER_SIZE] = {0};
    uint8_t dataRx[SPI_BUFFER_SIZE] = {0};
    
    uint8_t opcode[2] = {(OPCODE_RREG | address), 0x00};
    uint8_t numberOfBytes = buildSPIarray(opcode, dataTx);
    
    spiSendReceiveArrays(dataTx, dataRx, numberOfBytes);
    
    dataTx[0] = OPCODE_NULL;
    dataTx[1] = OPCODE_NULL;
    spiSendReceiveArrays(dataTx, dataRx, 2);
    
    return dataRx[0];
}

uint8_t writeSingleRegister(uint8_t address, uint8_t data) {
    uint8_t dataTx[SPI_BUFFER_SIZE] = {0};
    uint8_t dataRx[SPI_BUFFER_SIZE] = {0};
    
    uint8_t opcode[2] = {(OPCODE_WREG | address), data};
    uint8_t numberOfBytes = buildSPIarray(opcode, dataTx);
    
    spiSendReceiveArrays(dataTx, dataRx, numberOfBytes);
    return readSingleRegister(address);
}

int32_t readData() {
    uint8_t dataTx[SPI_BUFFER_SIZE] = {0};
    uint8_t dataRx[SPI_BUFFER_SIZE] = {0};
    
    uint8_t opcode[2] = {OPCODE_NULL, OPCODE_NULL};
    uint8_t numberOfBytes = buildSPIarray(opcode, dataTx);
    
    spiSendReceiveArrays(dataTx, dataRx, numberOfBytes);
    
    // Combine bytes and sign extend
    int32_t upperByte = ((int32_t)dataRx[0] << 24);
    int32_t middleByte = ((int32_t)dataRx[1] << 16);
    int32_t lowerByte = ((int32_t)dataRx[2] << 8);
    return (((int32_t)(upperByte | middleByte | lowerByte)) >> 8);
}

void setup() {
    SerialUSB.begin(2000000); // Baud rate is ignored for native USB
    while(!SerialUSB); // Wait for native USB serial connection
    
    // Step 1: Send unique ID
    SerialUSB.print("UNIQUE_ID:");
    for(size_t i = 0; i < UniqueIDsize; i++) {
      if (UniqueID[i] < 0x10) SerialUSB.print("0");
      SerialUSB.print(UniqueID[i], HEX);
    }
    SerialUSB.println();

    // Step 2: Wait for acknowledgment from Python
    while(SerialUSB.available() == 0) {
      ; // Wait for "ACK\n"
    }

    // Step 3: Read and verify acknowledgment
    String ack = SerialUSB.readStringUntil('\n');
    ack.trim();

    if(ack == "ACK") {
      SerialUSB.println("READY");
    } else {
      SerialUSB.println("ERROR");
    }

  // Handshake complete - ready for data streaming
  
  // Configure pins
    pinMode(CS_PIN, OUTPUT);
    pinMode(RESET_PIN, OUTPUT);
    pinMode(START_PIN, OUTPUT);
    
    // Default pin states
    digitalWrite(CS_PIN, HIGH);
    digitalWrite(RESET_PIN, HIGH);
    digitalWrite(START_PIN, HIGH);
    
    // Initialize SPI
    SPI.begin();
    delay(50);  // Power supply settling time
    
    // Reset sequence
    digitalWrite(RESET_PIN, LOW);
    delay(5);
    digitalWrite(RESET_PIN, HIGH);
    delay(5);

    // Initial register configuration
    uint8_t conf1_reg_data = 0b00;
    writeSingleRegister(CONFIG1_REG, conf1_reg_data);  // 24-bit mode, standard range
    delay(5);
    uint8_t conf2_reg_data = 0b1000;
    writeSingleRegister(CONFIG2_REG, conf2_reg_data);  // High-speed mode
    delay(5);
    uint8_t conf3_reg_data = 0b00;
    writeSingleRegister(CONFIG3_REG, conf3_reg_data);  // Internal oscillator
    delay(5);
    uint8_t filter_reg_data = 0b10010;
    writeSingleRegister(FILTER1_REG, filter_reg_data);  // OSR=5333, low-latency
    delay(5);

    // Verify device ID and configuration
    uint8_t deviceId = readSingleRegister(DEV_ID_REG);
    delay(5);
}

void loop() {
    // Read ADC data
    int32_t rawConversion = readData();
    
    // Send frame start marker
    SerialUSB.write(START_MARKER);
    
    // Send timestamp (microseconds since start)
    unsigned long timestamp = micros();
    SerialUSB.write((byte *)&timestamp, sizeof(timestamp));
    
    // Send the rawConversion value
    SerialUSB.write((byte *)&rawConversion, sizeof(rawConversion));
    

    // Calculate simple checksum (sum of all bytes)
    byte checksum = 0;
    byte* timestampBytes = (byte*)&timestamp;
    byte* conversionBytes = (byte*)&rawConversion;
    
    for(int i = 0; i < sizeof(timestamp); i++) {
        checksum += timestampBytes[i];
    }
    for(int i = 0; i < sizeof(rawConversion); i++) {
        checksum += conversionBytes[i];
    }
    
    // Send checksum
    SerialUSB.write(checksum);
    
    // Send frame end marker
    SerialUSB.write(END_MARKER);
    // delayMicroseconds(250);  // Delay for 0.25 milliseconds
}
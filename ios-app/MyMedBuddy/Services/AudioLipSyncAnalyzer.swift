//
//  AudioLipSyncAnalyzer.swift
//  MyMedBuddy
//
//  Real-time audio analysis for JARVIS lip sync
//  Analyzes audio output levels to drive mouth animation
//

import Foundation
import AVFoundation
import Accelerate

// MARK: - Audio Level Delegate
protocol AudioLipSyncDelegate: AnyObject {
    func audioLevelDidUpdate(_ level: Float)
    func audioDidStart()
    func audioDidStop()
}

// MARK: - Audio Lip Sync Analyzer
class AudioLipSyncAnalyzer: NSObject, ObservableObject {

    weak var delegate: AudioLipSyncDelegate?

    @Published var currentLevel: Float = 0.0
    @Published var isAnalyzing: Bool = false

    private var audioEngine: AVAudioEngine?
    private var playerNode: AVAudioPlayerNode?
    private var mixerNode: AVAudioMixerNode?

    private var levelUpdateTimer: Timer?
    private var smoothedLevel: Float = 0.0
    private let smoothingFactor: Float = 0.3

    // For analyzing played audio
    private var audioFile: AVAudioFile?
    private var audioBuffer: AVAudioPCMBuffer?

    override init() {
        super.init()
        setupAudioSession()
    }

    deinit {
        stopAnalyzing()
    }

    // MARK: - Setup

    private func setupAudioSession() {
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(
                .playAndRecord,
                mode: .default,
                options: [.defaultToSpeaker, .allowBluetoothHFP]
            )
            try session.setActive(true)
        } catch {
            print("Failed to setup audio session: \(error)")
        }
    }

    // MARK: - Analyze Audio File

    /// Analyze an audio file and provide real-time lip sync levels
    func analyzeAudioFile(at url: URL, completion: @escaping (Bool) -> Void) {
        do {
            audioFile = try AVAudioFile(forReading: url)

            guard let audioFile = audioFile else {
                completion(false)
                return
            }

            // Read entire file into buffer for analysis
            let format = audioFile.processingFormat
            let frameCount = AVAudioFrameCount(audioFile.length)

            audioBuffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: frameCount)
            try audioFile.read(into: audioBuffer!)

            completion(true)

        } catch {
            print("Failed to load audio file: \(error)")
            completion(false)
        }
    }

    /// Start playing and analyzing audio
    func playAndAnalyze(url: URL, levelCallback: @escaping (Float) -> Void) {
        stopAnalyzing()

        do {
            audioEngine = AVAudioEngine()
            playerNode = AVAudioPlayerNode()

            guard let engine = audioEngine, let player = playerNode else { return }

            engine.attach(player)

            let audioFile = try AVAudioFile(forReading: url)
            let format = audioFile.processingFormat

            // Connect player to main mixer
            engine.connect(player, to: engine.mainMixerNode, format: format)

            // Install tap on mixer to analyze audio levels
            let bufferSize: AVAudioFrameCount = 1024
            engine.mainMixerNode.installTap(onBus: 0, bufferSize: bufferSize, format: format) { [weak self] buffer, _ in
                self?.processAudioBuffer(buffer, callback: levelCallback)
            }

            try engine.start()

            // Schedule and play the file
            player.scheduleFile(audioFile, at: nil) { [weak self] in
                DispatchQueue.main.async {
                    self?.stopAnalyzing()
                    self?.delegate?.audioDidStop()
                    levelCallback(0)
                }
            }

            player.play()
            isAnalyzing = true
            delegate?.audioDidStart()

        } catch {
            print("Failed to play and analyze: \(error)")
        }
    }

    /// Process audio buffer to extract level
    private func processAudioBuffer(_ buffer: AVAudioPCMBuffer, callback: @escaping (Float) -> Void) {
        guard let channelData = buffer.floatChannelData else { return }

        let channelDataValue = channelData.pointee
        let channelDataValueArray = stride(from: 0, to: Int(buffer.frameLength), by: buffer.stride).map { channelDataValue[$0] }

        // Calculate RMS (Root Mean Square) for audio level
        var rms: Float = 0
        vDSP_measqv(channelDataValueArray, 1, &rms, vDSP_Length(channelDataValueArray.count))
        rms = sqrt(rms)

        // Convert to normalized level (0-1)
        let normalizedLevel = min(rms * 5, 1.0) // Amplify and clamp

        // Apply smoothing
        smoothedLevel = smoothedLevel * (1 - smoothingFactor) + normalizedLevel * smoothingFactor

        DispatchQueue.main.async { [weak self] in
            self?.currentLevel = self?.smoothedLevel ?? 0
            self?.delegate?.audioLevelDidUpdate(self?.smoothedLevel ?? 0)
            callback(self?.smoothedLevel ?? 0)
        }
    }

    // MARK: - Real-time Microphone Analysis (for voice input)

    func startMicrophoneAnalysis(levelCallback: @escaping (Float) -> Void) {
        stopAnalyzing()

        audioEngine = AVAudioEngine()
        guard let engine = audioEngine else { return }

        let inputNode = engine.inputNode
        let format = inputNode.outputFormat(forBus: 0)

        let bufferSize: AVAudioFrameCount = 1024
        inputNode.installTap(onBus: 0, bufferSize: bufferSize, format: format) { [weak self] buffer, _ in
            self?.processAudioBuffer(buffer, callback: levelCallback)
        }

        do {
            try engine.start()
            isAnalyzing = true
            delegate?.audioDidStart()
        } catch {
            print("Failed to start microphone analysis: \(error)")
        }
    }

    // MARK: - Stop

    func stopAnalyzing() {
        playerNode?.stop()
        audioEngine?.mainMixerNode.removeTap(onBus: 0)
        audioEngine?.inputNode.removeTap(onBus: 0)
        audioEngine?.stop()

        audioEngine = nil
        playerNode = nil

        isAnalyzing = false
        currentLevel = 0
        smoothedLevel = 0
    }

    // MARK: - Simulated Levels (for testing without audio)

    func simulateSpeaking(duration: TimeInterval, levelCallback: @escaping (Float) -> Void) {
        isAnalyzing = true
        delegate?.audioDidStart()

        var elapsed: TimeInterval = 0
        let interval: TimeInterval = 0.05

        levelUpdateTimer = Timer.scheduledTimer(withTimeInterval: interval, repeats: true) { [weak self] timer in
            elapsed += interval

            if elapsed >= duration {
                timer.invalidate()
                self?.isAnalyzing = false
                self?.delegate?.audioDidStop()
                levelCallback(0)
                return
            }

            // Generate realistic speech-like audio levels
            let baseLevel = Float.random(in: 0.3...0.7)
            let variation = Float(sin(elapsed * 10.0)) * 0.2
            let pause: Float = Float.random(in: 0...1) > 0.9 ? 0.0 : 1.0 // Occasional pauses

            let level = max(Float.zero, min(Float(1.0), (baseLevel + variation) * pause))

            DispatchQueue.main.async {
                self?.currentLevel = level
                self?.delegate?.audioLevelDidUpdate(level)
                levelCallback(level)
            }
        }
    }

    func stopSimulation() {
        levelUpdateTimer?.invalidate()
        levelUpdateTimer = nil
        isAnalyzing = false
        currentLevel = 0
    }
}

// MARK: - Audio Level Visualizer (for debugging)
import SwiftUI

struct AudioLevelVisualizerView: View {
    let level: Float

    var body: some View {
        GeometryReader { geometry in
            HStack(spacing: 2) {
                ForEach(0..<20, id: \.self) { index in
                    RoundedRectangle(cornerRadius: 2)
                        .fill(barColor(for: index))
                        .frame(width: (geometry.size.width - 38) / 20)
                        .frame(height: barHeight(for: index, totalHeight: geometry.size.height))
                }
            }
        }
    }

    private func barHeight(for index: Int, totalHeight: CGFloat) -> CGFloat {
        let threshold = Float(index) / 20.0
        let isActive = level > threshold
        return isActive ? totalHeight : totalHeight * 0.2
    }

    private func barColor(for index: Int) -> Color {
        let threshold = Float(index) / 20.0
        if level > threshold {
            if index < 14 {
                return .cyan
            } else if index < 17 {
                return .yellow
            } else {
                return .red
            }
        }
        return .cyan.opacity(0.3)
    }
}

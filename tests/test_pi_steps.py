"""The step builders without PixInsight: every builder sets exactly the writable parameters
a fresh PixInsight 1.9.5 instance declares for its process, every step renders into a
session script, and the record of what ran on a real instance matches the builders."""

import re
from pathlib import Path

import numpy as np
import tifffile

from astro_rsi.contracts import PiSession
from astro_rsi.pi import steps as st
from astro_rsi.pi.export import verify_tiff16
from astro_rsi.pi.script import render_session

# Writable parameter names from toSource() of fresh PixInsight 1.9.5 instances.
DECLARED = {
    "BlurXTerminator": (
        "ml_version correct_only sharpen_stars adjust_star_halos nonstellar_diameter "
        "auto_nonstellar_psf sharpen_nonstellar lunar_planetary overlap"
    ).split(),
    "NoiseXTerminator": (
        "ml_version denoise enable_color_separation enable_frequency_separation "
        "denoise_intensity denoise_color denoise_high_freq denoise_low_freq "
        "denoise_intensity_high_freq denoise_intensity_low_freq denoise_color_high_freq "
        "denoise_color_low_freq frequency_scale iterations detail overlap"
    ).split(),
    "StarXTerminator": (
        "ml_version output_stars unscreen remove_stars remove_spikes remove_aureoles "
        "remove_reflections overlap"
    ).split(),
    "GradientCorrection": (
        "reference lowThreshold lowTolerance highThreshold highTolerance iterations scale "
        "smoothness downsamplingFactor protection protectionThreshold protectionAmount "
        "protectionSmoothingFactor lowClippingLevel automaticConvergence convergenceLimit "
        "maxIterations useSimplification simplificationDegree simplificationScale "
        "generateSimpleModel generateGradientModel generateProtectionMasks gridSamplingDelta"
    ).split(),
    "SpectrophotometricColorCalibration": (
        "applyCalibration narrowbandMode narrowbandOptimizeStars whiteReferenceSpectrum "
        "whiteReferenceName redFilterTrCurve redFilterName greenFilterTrCurve greenFilterName "
        "blueFilterTrCurve blueFilterName redFilterWavelength redFilterBandwidth "
        "greenFilterWavelength greenFilterBandwidth blueFilterWavelength blueFilterBandwidth "
        "deviceQECurve deviceQECurveName broadbandIntegrationStepSize narrowbandIntegrationSteps "
        "catalogId limitMagnitude autoLimitMagnitude targetSourceCount psfStructureLayers "
        "saturationThreshold saturationRelative saturationShrinkFactor psfNoiseLayers "
        "psfHotPixelFilterRadius psfNoiseReductionFilterRadius psfMinStructureSize psfMinSNR "
        "psfAllowClusteredSources psfType psfGrowth psfMaxStars psfSearchTolerance "
        "psfChannelSearchTolerance neutralizeBackground backgroundReferenceViewId backgroundLow "
        "backgroundHigh backgroundUseROI backgroundROIX0 backgroundROIY0 backgroundROIX1 "
        "backgroundROIY1 generateGraphs generateStarMaps generateTextFiles outputDirectory"
    ).split(),
    "SpectrophotometricFluxCalibration": (
        "narrowbandMode grayFilterTrCurve grayFilterName redFilterTrCurve redFilterName "
        "greenFilterTrCurve greenFilterName blueFilterTrCurve blueFilterName grayFilterWavelength "
        "grayFilterBandwidth redFilterWavelength redFilterBandwidth greenFilterWavelength "
        "greenFilterBandwidth blueFilterWavelength blueFilterBandwidth deviceQECurve "
        "deviceQECurveName broadbandIntegrationStepSize narrowbandIntegrationSteps rejectionLimit "
        "catalogId minMagnitude limitMagnitude autoLimitMagnitude psfStructureLayers "
        "saturationThreshold saturationRelative saturationShrinkFactor psfNoiseLayers "
        "psfHotPixelFilterRadius psfNoiseReductionFilterRadius psfMinStructureSize psfMinSNR "
        "psfAllowClusteredSources psfType psfGrowth psfMaxStars psfSearchTolerance "
        "psfChannelSearchTolerance generateGraphs generateStarMaps generateTextFiles "
        "outputDirectory"
    ).split(),
    "MultiscaleGradientCorrection": (
        "useMARSDatabase marsDatabaseFiles grayMARSFilter redMARSFilter greenMARSFilter "
        "blueMARSFilter referenceImageId gradientScale structureSeparation modelSmoothness "
        "minFieldRatio maxFieldRatio enforceFieldLimits scaleFactorRK scaleFactorG scaleFactorB "
        "showGradientModel command"
    ).split(),
    "ChannelCombination": ["colorSpace", "channels", "inheritAstrometricSolution"],
    "LRGBCombination": (
        "channels mL mc clipHighlights noiseReduction layersRemoved layersProtected "
        "inheritAstrometricSolution"
    ).split(),
    "HistogramTransformation": ["H"],
    "CurvesTransformation": "R Rt G Gt B Bt K Kt A At L Lt a at b bt c ct H Ht S St".split(),
    "PixelMath": (
        "expression expression1 expression2 expression3 useSingleExpression symbols "
        "clearImageCacheAndExit cacheGeneratedImages generateOutput singleThreaded optimization "
        "use64BitWorkingImage rescale rescaleLower rescaleUpper truncate truncateLower "
        "truncateUpper createNewImage showNewImage newImageId newImageWidth newImageHeight "
        "newImageAlpha newImageColorSpace newImageSampleFormat"
    ).split(),
    "Gaia": (
        "command centerRA centerDec radius magnitudeLow magnitudeHigh sourceLimit excessLimit "
        "requiredFlags inclusionFlags exclusionFlags normalizeSpectrum photonFluxUnits verbosity "
        "dataRelease sortBy generateTextOutput generateBinaryOutput textFormat textHeaders "
        "outputFilePath databaseFilePaths"
    ).split(),
    "RangeSelection": (
        "lowRange highRange fuzziness smoothness screening toLightness invert"
    ).split(),
    "StarMask": (
        "shadowsClipping midtonesBalance highlightsClipping waveletLayers structureContours "
        "noiseThreshold aggregateStructures binarizeStructures largeScaleGrowth smallScaleGrowth "
        "growthCompensation smoothness invert truncation limit mode"
    ).split(),
    "ChannelExtraction": "colorSpace channels sampleFormat inheritAstrometricSolution".split(),
    "Convolution": (
        "mode sigma shape aspectRatio rotationAngle filterSource rescaleHighPass viewId"
    ).split(),
    "AutomaticBackgroundExtractor": (
        "tolerance deviation unbalance minBoxFraction maxBackground minBackground "
        "useBrightnessLimits polyDegree boxSize boxSeparation modelImageSampleFormat abeDownsample "
        "writeSampleBoxes justTrySamples targetCorrection normalize discardModel replaceTarget "
        "correctedImageId correctedImageSampleFormat verboseCoefficients compareModel "
        "compareFactor"
    ).split(),
    "DynamicBackgroundExtraction": (
        "data numberOfChannels derivativeOrder smoothing ignoreWeights modelId modelWidth "
        "modelHeight downsample modelSampleFormat targetCorrection normalize discardModel "
        "replaceTarget correctedImageId correctedImageSampleFormat samples imageWidth imageHeight "
        "symmetryCenterX symmetryCenterY tolerance shadowsRelaxation minSampleFraction "
        "defaultSampleRadius samplesPerRow minWeight sampleColor selectedSampleColor "
        "selectedSampleFillColor badSampleColor badSampleFillColor axisColor"
    ).split(),
    "BackgroundNeutralization": (
        "backgroundReferenceViewId backgroundLow backgroundHigh useROI roiX0 roiY0 roiX1 roiY1 "
        "mode targetBackground"
    ).split(),
    "ColorCalibration": (
        "whiteReferenceViewId whiteLow whiteHigh whiteUseROI whiteROIX0 whiteROIY0 whiteROIX1 "
        "whiteROIY1 structureDetection structureLayers noiseLayers manualWhiteBalance "
        "manualRedFactor manualGreenFactor manualBlueFactor backgroundReferenceViewId "
        "backgroundLow backgroundHigh backgroundUseROI backgroundROIX0 backgroundROIY0 "
        "backgroundROIX1 backgroundROIY1 outputWhiteReferenceMask outputBackgroundReferenceMask"
    ).split(),
    "SCNR": "amount protectionMethod colorToRemove preserveLightness".split(),
    "ColorSaturation": "HS HSt hueShift".split(),
    "ICCProfileTransformation": (
        "targetProfile toDefaultProfile renderingIntent useBlackPointCompensation "
        "useFloatingPointTransformation"
    ).split(),
    "AssignICCProfile": "targetProfile mode".split(),
    "GeneralizedHyperbolicStretch": (
        "stretchType stretchChannel inverse stretchFactor localIntensity symmetryPoint "
        "highlightProtection shadowProtection blackPoint whitePoint colourBlend clipType "
        "useRGBWorkingSpace"
    ).split(),
    "ArcsinhStretch": "stretch blackPoint protectHighlights useRGBWS previewClipped".split(),
    "MaskedStretch": (
        "targetBackground numberOfIterations clippingFraction backgroundReferenceViewId "
        "backgroundLow backgroundHigh useROI roiX0 roiY0 roiX1 roiY1 maskType"
    ).split(),
    "AutoHistogram": (
        "clip clipTogether clipLowR clipLowG clipLowB clipHighR clipHighG clipHighB stretch "
        "stretchTogether stretchMethod targetMedianR targetMedianG targetMedianB"
    ).split(),
    "MultiscaleLinearTransform": (
        "layers transform scaleDelta scalingFunctionData scalingFunctionRowFilter "
        "scalingFunctionColFilter scalingFunctionNoiseSigma scalingFunctionName linearMask "
        "linearMaskAmpFactor linearMaskSmoothness linearMaskInverted linearMaskPreview "
        "largeScaleFunction curveBreakPoint noiseThresholding noiseThresholdingAmount "
        "noiseThreshold softThresholding useMultiresolutionSupport deringing deringingDark "
        "deringingBright outputDeringingMaps lowRange highRange previewMode previewLayer "
        "toLuminance toChrominance linear"
    ).split(),
    "MultiscaleMedianTransform": (
        "layers transform medianWaveletThreshold scaleDelta linearMask linearMaskAmpFactor "
        "linearMaskSmoothness linearMaskInverted linearMaskPreview lowRange highRange previewMode "
        "previewLayer toLuminance toChrominance linear"
    ).split(),
    "HDRMultiscaleTransform": (
        "numberOfLayers numberOfIterations invertedIterations overdrive medianTransform "
        "scalingFunctionData scalingFunctionRowFilter scalingFunctionColFilter scalingFunctionName "
        "deringing smallScaleDeringing largeScaleDeringing outputDeringingMaps midtonesBalanceMode "
        "midtonesBalance toIntensity toLightness preserveHue lightnessMask intensity"
    ).split(),
    "LocalHistogramEqualization": "radius histogramBins slopeLimit amount circularKernel".split(),
    "UnsharpMask": (
        "sigma amount useLuminance linear deringing deringingDark deringingBright "
        "outputDeringingMaps rangeLow rangeHigh"
    ).split(),
    "Deconvolution": (
        "algorithm numberOfIterations deringing deringingDark deringingBright deringingSupport "
        "deringingSupportAmount deringingSupportViewId toLuminance psfMode psfSigma psfShape "
        "psfAspectRatio psfRotationAngle psfMotionLength psfMotionRotationAngle psfViewId "
        "psfFFTSizeLimit useRegularization waveletLayers noiseModel numberOfWaveletLayers "
        "scalingFunction convergence rangeLow rangeHigh iterations"
    ).split(),
    "TGVDenoise": (
        "rgbkMode filterEnabledL filterEnabledC strengthL strengthC edgeProtectionL "
        "edgeProtectionC smoothnessL smoothnessC maxIterationsL maxIterationsC convergenceEnabledL "
        "convergenceEnabledC convergenceLimitL convergenceLimitC supportEnabled supportViewId "
        "supportPreview supportRemovedWaveletLayers supportShadowsClip supportHighlightsClip "
        "supportMidtonesBalance"
    ).split(),
    "DeepSNR": "linear model amount shadows_clipping target_background".split(),
    "IntegerResample": (
        "zoomFactor downsamplingMode xResolution yResolution metric forceResolution "
        "gammaCorrection noGUIMessages"
    ).split(),
    "Resample": (
        "xSize ySize mode absoluteMode xResolution yResolution metric forceResolution "
        "interpolation clampingThreshold smoothness gammaCorrection noGUIMessages"
    ).split(),
    "Crop": (
        "leftMargin topMargin rightMargin bottomMargin mode xResolution yResolution metric "
        "forceResolution red green blue alpha noGUIMessages"
    ).split(),
    "DynamicCrop": (
        "refWidth refHeight outWidth outHeight centerX centerY width height angle scaleX scaleY "
        "optimizeFast interpolation clampingThreshold smoothness gammaCorrection xResolution "
        "yResolution metric forceResolution red green blue alpha noGUIMessages"
    ).split(),
    "FastRotation": "mode noGUIMessages".split(),
    "Rotation": (
        "angle optimizeFast interpolation clampingThreshold smoothness gammaCorrection red green "
        "blue alpha noGUIMessages"
    ).split(),
}

ABS = Path("/abs")
F = (0.0, 0.0, 0.0, 1.0)
LAYER = (True, 0.0, False, 3.0, 1.0, 1)
MLAYER = (True, 0.0, False, 1.0, 1.0, 0.0)


def every_builder():
    """One step from every builder, with every argument given."""
    yield st.blur_xterminator(
        "a",
        "L",
        ml_version=5,
        correct_only=True,
        sharpen_stars=0.1,
        adjust_star_halos=0.0,
        sharpen_nonstellar=0.0,
        auto_nonstellar_psf=True,
        nonstellar_diameter=0.0,
        lunar_planetary=False,
        overlap=0.2,
    )
    yield st.noise_xterminator(
        "a", "L", ml_version=0, denoise=0.5, detail=0.15, iterations=2, overlap=0.2
    )
    yield st.star_xterminator(
        "a",
        "L",
        stars_view="S",
        ml_version=0,
        unscreen=False,
        remove_spikes=True,
        remove_aureoles=True,
        remove_reflections=False,
        overlap=0.2,
    )
    yield st.gradient_correction("a", "L", settings=st.GRADIENT_CORRECTION_1_9_5)
    yield st.gaia_configure("a", release="DR3_SP", files=[ABS / "g.xpsd"])
    yield st.spcc(
        "a",
        "RGB",
        red_curve="r",
        green_curve="g",
        blue_curve="b",
        qe_curve="q",
        white_reference_name="w",
        neutralize_background=True,
        background_low=-2.8,
        background_high=2.0,
        background_roi=None,
        background_view=None,
        settings=st.SPCC_SETTINGS_1_9_5,
    )
    yield st.spfc(
        "a", "L", gray_curve="l", rgb_curves=None, qe_curve="q", settings=st.SPFC_SETTINGS_1_9_5
    )
    yield st.mgc(
        "a",
        "L",
        mars_files=[ABS / "m.xmars"],
        reference_view=None,
        mars_filters=("R", "R", "G", "B"),
        gradient_scale=1024,
        structure_separation=3,
        model_smoothness=1.0,
        min_field_ratio=0.017,
        max_field_ratio=0.167,
        enforce_field_limits=True,
        scale_factors=(1.0, 1.0, 1.0),
        model_view="model",
    )
    yield st.channel_combination(
        "a", red="R", green="G", blue="B", output="RGB", inherit_astrometric_solution=True
    )
    yield st.lrgb_combination(
        "a",
        "RGB",
        luminance="L",
        lightness=0.5,
        saturation=0.5,
        clip_highlights=True,
        noise_reduction=(4, 2),
        inherit_astrometric_solution=True,
    )
    yield st.histogram_transformation("a", "L", rows=st.stretch_rows(0.01, 0.2, 1.0))
    yield st.curves_transformation("a", "L", curves={}, mask=None)
    yield st.pixel_math(
        "a",
        "L",
        expression="$T",
        symbols="",
        rescale=False,
        truncate=True,
        use_64bit=False,
        new_image=None,
        mask=None,
    )
    yield st.range_selection(
        "a",
        "L",
        output="M",
        low=0.1,
        high=1.0,
        fuzziness=0.0,
        smoothness=0.0,
        screening=False,
        to_lightness=True,
        invert=False,
    )
    yield st.star_mask(
        "a",
        "L",
        output="M",
        mode="StarMask",
        shadows_clipping=0.0,
        midtones_balance=0.1,
        highlights_clipping=1.0,
        wavelet_layers=5,
        structure_contours=False,
        noise_threshold=0.5,
        aggregate_structures=False,
        binarize_structures=False,
        large_scale_growth=2,
        small_scale_growth=1,
        growth_compensation=2,
        smoothness=16,
        invert=False,
        truncation=1.0,
        limit=1.0,
    )
    yield st.channel_extraction(
        "a",
        "RGB",
        color_space="CIELab",
        outputs=("l", None, "b"),
        sample_format="f32",
        inherit_astrometric_solution=True,
    )
    yield st.channel_combination_in(
        "a",
        color_space="CIELab",
        channels=("l", "a", "b"),
        output="O",
        inherit_astrometric_solution=True,
    )
    yield st.convolution(
        "a", "L", sigma=2.0, shape=2.0, aspect_ratio=1.0, rotation_angle=0.0, mask=None
    )
    yield st.binarize("a", "L", threshold=0.2, new_image="B")
    yield st.automatic_background_extractor(
        "a",
        "L",
        poly_degree=2,
        box_size=5,
        box_separation=5,
        tolerance=1.0,
        deviation=0.8,
        unbalance=1.8,
        min_box_fraction=0.05,
        use_brightness_limits=False,
        min_background=0.0,
        max_background=1.0,
        downsample=2.0,
        correction="Subtract",
        normalize=True,
        model_view="M",
    )
    yield st.dynamic_background_extraction(
        "a",
        "L",
        width=100,
        height=50,
        samples=[(10, 10, 5, (0.1,)), (90, 40, 5, (0.2,))],
        derivative_order=2,
        smoothing=0.25,
        downsample=2,
        correction="Subtract",
        normalize=False,
        model_view=None,
    )
    yield st.background_neutralization(
        "a",
        "RGB",
        background_view=None,
        background_low=0.0,
        background_high=0.1,
        background_roi=(1, 2, 30, 40),
        mode="TargetBackground",
        target_background=0.002,
    )
    yield st.color_calibration(
        "a",
        "RGB",
        white_view=None,
        white_low=0.0,
        white_high=0.9,
        white_roi=None,
        structure_detection=True,
        structure_layers=5,
        noise_layers=1,
        background_view="BG",
        background_low=0.0,
        background_high=0.1,
        background_roi=None,
    )
    yield st.scnr(
        "a",
        "RGB",
        amount=1.0,
        protection="AverageNeutral",
        colour="Green",
        preserve_lightness=True,
        mask=None,
    )
    yield st.color_saturation(
        "a",
        "RGB",
        points=[[0, 0.2], [1, 0.2]],
        interpolation="AkimaSubsplines",
        hue_shift=0.0,
        mask=None,
    )
    yield st.assign_icc_profile("a", "RGB", profile="sRGB IEC61966-2.1")
    yield st.icc_profile_transformation(
        "a",
        "RGB",
        profile="Adobe RGB (1998)",
        intent="Perceptual",
        black_point_compensation=False,
        floating_point=True,
    )
    yield st.generalized_hyperbolic_stretch(
        "a",
        "L",
        stretch_type="GeneralisedHyperbolic",
        channel="RGB",
        inverse=False,
        stretch_factor=3.0,
        local_intensity=1.0,
        symmetry_point=0.01,
        shadow_protection=0.0,
        highlight_protection=1.0,
        black_point=0.0,
        white_point=1.0,
        colour_blend=1.0,
        clip_type="Clip",
        use_rgb_working_space=False,
        mask=None,
    )
    yield st.arcsinh_stretch(
        "a",
        "L",
        stretch=10.0,
        black_point=0.0,
        protect_highlights=False,
        use_rgb_working_space=False,
    )
    yield st.masked_stretch(
        "a",
        "L",
        target_background=0.12,
        iterations=100,
        clipping_fraction=0.0005,
        background_view=None,
        background_low=0.0,
        background_high=0.05,
        background_roi=None,
        mask_type="Intensity",
    )
    yield st.auto_histogram(
        "a",
        "RGB",
        clip_low=(0.01, 0.01, 0.01),
        clip_high=(0.0, 0.0, 0.0),
        clip_together=True,
        target_median=(0.12, 0.12, 0.12),
        stretch_together=True,
        method="MTF",
    )
    yield st.multiscale_linear_transform(
        "a",
        "L",
        layers=[LAYER] * 5,
        transform="StarletTransform",
        deringing=(0.1, 0.0),
        to_luminance=True,
        to_chrominance=True,
        linear=False,
        mask=None,
    )
    yield st.multiscale_median_transform(
        "a",
        "L",
        layers=[MLAYER] * 5,
        transform="MultiscaleMedianTransform",
        median_wavelet_threshold=5.0,
        to_luminance=True,
        to_chrominance=True,
        linear=False,
        mask=None,
    )
    yield st.hdr_multiscale_transform(
        "a",
        "L",
        layers=6,
        iterations=1,
        inverted_iterations=True,
        overdrive=0.0,
        median_transform=False,
        deringing=None,
        midtones_balance=0.4,
        to_intensity=False,
        to_lightness=True,
        preserve_hue=False,
        lightness_mask=True,
        intensity=1.0,
        mask=None,
    )
    yield st.local_histogram_equalization(
        "a",
        "L",
        radius=64,
        bins="Bit12",
        slope_limit=2.0,
        amount=0.5,
        circular_kernel=True,
        mask=None,
    )
    yield st.unsharp_mask(
        "a",
        "L",
        sigma=2.0,
        amount=0.5,
        use_luminance=True,
        linear=False,
        deringing=None,
        range_low=0.0,
        range_high=0.0,
        mask=None,
    )
    yield st.deconvolution(
        "a",
        "L",
        algorithm="RichardsonLucy",
        iterations=20,
        psf_sigma=1.8,
        psf_shape=2.0,
        psf_aspect_ratio=1.0,
        psf_rotation_angle=0.0,
        regularization=[(3.0, 1.0)],
        noise_model="Gaussian",
        deringing=None,
        to_luminance=True,
        range_low=0.0,
        range_high=0.0,
        mask=None,
    )
    yield st.tgv_denoise(
        "a", "L", rgbk_mode=True, lightness=(5.0, 5e-5, 2.0, 100, None), chrominance=None, mask=None
    )
    yield st.deep_snr(
        "a",
        "L",
        linear=True,
        model="v2",
        amount=1.0,
        shadows_clipping=-2.8,
        target_background=0.25,
        mask=None,
    )
    yield st.integer_resample("a", "L", zoom=-2, mode="Average")
    yield st.resample(
        "a",
        "L",
        width=512,
        height=400,
        interpolation="Lanczos3",
        clamping_threshold=0.3,
        smoothness=1.5,
    )
    yield st.crop("a", "L", left=1, top=2, right=3, bottom=4, fill=F)
    yield st.dynamic_crop(
        "a",
        "L",
        image_width=100,
        image_height=80,
        center_x=50.0,
        center_y=40.0,
        width=20.0,
        height=10.0,
        angle_deg=0.0,
        interpolation="Auto",
        clamping_threshold=0.3,
        smoothness=1.5,
        fill=F,
    )
    yield st.fast_rotation("a", "L", mode="Rotate90CW")
    yield st.rotation(
        "a",
        "L",
        angle_deg=90.0,
        interpolation="BicubicSpline",
        clamping_threshold=0.3,
        smoothness=1.5,
        fill=F,
    )
    yield st.saturation_curve(
        "a", "RGB", points=[[0, 0], [0.5, 0.6], [1, 1]], interpolation="Linear", mask=None
    )


def test_every_builder_sets_exactly_the_declared_parameters():
    seen = set()
    for step in every_builder():
        names = [k for k in step.params if not k.startswith("$")]
        assert sorted(names) == sorted(DECLARED[step.process]), step.process
        seen.add(step.process)
    assert seen == set(DECLARED)


def test_every_builder_renders():
    steps = tuple(
        s.__class__(f"s{i}", s.process, s.params, s.target, s.mask, s.capture, s.script, s.creates)
        for i, s in enumerate(every_builder())
    )
    text = render_session(PiSession({}, steps, {}, 60), Path("/w/result.json"))
    assert "DynamicBackgroundExtraction.prototype.Subtract" in text


def test_tiff_verification_catches_each_defect(tmp_path):
    want = np.linspace(0, 1, 2 * 3 * 3).reshape(2, 3, 3)
    good = np.rint(want * 65535).astype(np.uint16)
    icc = b"\x00\x00\x02\x0cfake profile sRGB IEC61966"
    tifffile.imwrite(tmp_path / "ok.tif", good, photometric="rgb", iccprofile=icc)
    assert verify_tiff16(tmp_path / "ok.tif", shape=(2, 3, 3), expected=want, icc_marker=b"sRGB").ok
    tifffile.imwrite(tmp_path / "noicc.tif", good, photometric="rgb")
    assert (
        "no embedded ICC"
        in verify_tiff16(
            tmp_path / "noicc.tif", shape=(2, 3, 3), expected=None, icc_marker=b"sRGB"
        ).detail
    )
    tifffile.imwrite(tmp_path / "f.tif", want.astype(np.float32), photometric="rgb", iccprofile=icc)
    assert (
        "float32"
        in verify_tiff16(
            tmp_path / "f.tif", shape=(2, 3, 3), expected=None, icc_marker=b"sRGB"
        ).detail
    )
    bad = good.copy()
    bad[0, 0, 0] += 3
    tifffile.imwrite(tmp_path / "px.tif", bad, photometric="rgb", iccprofile=icc)
    assert (
        "3 steps"
        in verify_tiff16(
            tmp_path / "px.tif", shape=(2, 3, 3), expected=want, icc_marker=b"sRGB"
        ).detail
    )
    assert (
        "does not contain"
        in verify_tiff16(
            tmp_path / "ok.tif", shape=(2, 3, 3), expected=None, icc_marker=b"Adobe"
        ).detail
    )
    assert (
        "shape"
        in verify_tiff16(
            tmp_path / "ok.tif", shape=(3, 3), expected=None, icc_marker=b"sRGB"
        ).detail
    )


def test_verified_record_and_doctor_listing():
    from astro_rsi.pi.doctor import unproven_processes, verified_processes

    proven = verified_processes()
    assert set(proven) <= set(st.PROCESSES)
    assert all(set(v) == {"pixinsight", "date", "measured"} for v in proven.values())
    assert not any("/Users" in v["measured"] or "~/" in v["measured"] for v in proven.values())
    assert unproven_processes("1.9.5") == tuple(p for p in st.PROCESSES if p not in proven)
    assert unproven_processes("1.9.6") == st.PROCESSES  # nothing carries over to another version
    seen = {s.process for s in every_builder()}
    assert seen <= set(st.PROCESSES)


# Messier, NGC and IC designations: proofs describe a field by what it is (size, kind), not
# by which object it was.
_DESIGNATION = re.compile(r"\b(?:M|NGC|IC) ?\d")


def test_the_bridge_names_no_target():
    from astro_rsi import pi

    hits = []
    for path in sorted(Path(pi.__file__).parent.iterdir()):
        if path.suffix in {".py", ".js", ".json"}:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _DESIGNATION.search(line):
                    hits.append(f"{path.name}:{number}: {_DESIGNATION.search(line).group(0)}")
    assert not hits, hits


POINTS = [
    {"x": 0.5, "y": 0.5, "ra_deg": 120.0, "dec_deg": -20.0},
    {"x": 9.5, "y": 4.5, "ra_deg": 120.1, "dec_deg": -19.9},
]
LIMITS = dict(min_stars=300, max_rms_px=0.75, tolerance_arcsec=0.5, trust="engine")


def test_solve_step_includes_the_solver_and_sets_every_setting(tmp_path):
    s = st.solve(
        "solve",
        "L",
        install_dir=Path("/Apps/PixInsight"),
        observation_jd=2460000.5,
        check_points=POINTS,
        **LIMITS,
    )
    assert (st.SOLVE_MIN_STARS, st.SOLVE_MAX_RMS_PX, st.SOLVE_GRID_ARCSEC) == (300, 0.75, 1.0)
    assert (
        '"pixinsight"'
        in st.solve(
            "s",
            "L",
            install_dir=Path("/A"),
            observation_jd=2460000.5,
            check_points=POINTS,
            **{**LIMITS, "trust": "pixinsight"},
        ).script
    )
    assert s.process == "script" and s.target == "L" and s.params == {} and not s.creates
    lines = [ln for ln in s.script.splitlines() if ln.startswith("// astro-rsi-preamble: ")]
    assert lines == [
        "// astro-rsi-preamble: #engine v8",
        "// astro-rsi-preamble: #define USE_SOLVER_LIBRARY true",
        '// astro-rsi-preamble: #define SETTINGS_MODULE "AstroRsiSolver"',
        '// astro-rsi-preamble: #include "/Apps/PixInsight/src/scripts/ImageSolver/ImageSolver.js"',
    ]
    for needle in (
        "CatalogMode.LocalXPSDServer",
        '"GaiaDR3_XPSD"',
        "solveImage(w)",
        "2460000.5",
        "AstrometricSolution:ControlPoints:Image",
        "[0.5, 0.5, 120.0, -20.0]",
        "n < 300 ",
        "rms <= 0.75",
        "worst > 0.5",
        st.SOLVE_DISAGREES,
        '!= "pixinsight"',
    ):
        assert needle in s.script
    assert "SaveSettings" not in s.script and "SaveParameters" not in s.script
    text = render_session(
        PiSession({"L": tmp_path / "L.fits"}, (s,), {}, 60), Path("/w/result.json")
    )
    assert text.split("\n")[1] == "#engine v8"

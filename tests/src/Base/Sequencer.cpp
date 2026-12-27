// SPDX-License-Identifier: LGPL-2.1-or-later

// FreeCAD-CH (ops#1517): a cancel inside nested launchers

#include <gtest/gtest.h>

#include <Base/Sequencer.h>

namespace
{
class TestSequencer: public Base::SequencerBase
{
public:
    void cancel()
    {
        tryToCancel();
    }
    int steps = 0;

protected:
    void nextStep(bool /*canAbort*/) override
    {
        ++steps;
    }
};
}  // namespace

// A geometry call's launcher ends inside a recompute's: the recompute's cancel stays
TEST(Sequencer, aNestedStopKeepsTheOutermostCancel)
{
    TestSequencer sequencer;
    Base::SequencerLauncher outer("outer", 10);
    sequencer.cancel();
    {
        Base::SequencerLauncher inner("inner", 100);
        inner.stop();
    }
    EXPECT_TRUE(sequencer.cancelRequested());
    outer.stop();
    EXPECT_FALSE(sequencer.cancelRequested());
}

// Of 1000 steps only every tenth is shown, but a cancel is asked about at the next one
TEST(Sequencer, aCancelIsShownAtTheNextStep)
{
    TestSequencer sequencer;
    Base::SequencerLauncher outer("outer", 1000);
    outer.next(true);
    const int shown = sequencer.steps;
    outer.next(true);
    EXPECT_EQ(sequencer.steps, shown);
    sequencer.cancel();
    outer.next(true);
    EXPECT_EQ(sequencer.steps, shown + 1);
}

// Who computes and is told of the cancel gives up: a stop. A display that only asks is none
TEST(Sequencer, aCancelThatStopsAComputationIsCounted)
{
    TestSequencer sequencer;
    Base::SequencerLauncher outer("outer", 10);
    const unsigned long before = Base::SequencerBase::stopCount();
    EXPECT_FALSE(outer.wasCanceled());
    sequencer.cancel();
    EXPECT_TRUE(sequencer.cancelRequested());
    EXPECT_EQ(Base::SequencerBase::stopCount(), before);
    EXPECT_TRUE(outer.wasCanceled());
    EXPECT_GT(Base::SequencerBase::stopCount(), before);
}
